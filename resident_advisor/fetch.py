"""Transport for /resident-advisor/*: one endpoint, ra.co's own GraphQL
service, read with curl_cffi (chrome TLS). No browser, no login, no cookie
and no token: the call a page makes for its records answers a client that
has never opened the site.

  POST https://ra.co/graphql   {"operationName", "variables", "query"}

Every record of the site comes from it: events, the events search, venues,
artists, promoters, labels, the site search, the country / area tree and the
genre list (queries.py holds the documents). The HTML pages stand behind
DataDome bot protection (every ra.co page answers 403 and sets a `datadome`
cookie until DataDome's script has run in a browser) and are never read; the
GraphQL call passed on every exit measured (notes/config/resident_advisor.md).

Exit: config.RESIDENT_ADVISOR_EXIT (the pod's own IP; the pod probe table is
in notes/config/resident_advisor.md).

Failure taxonomy (scraper_errors.py):

  ResidentAdvisorBlocked       HTTP 403 / 429, or DataDome's challenge in
                               place of JSON (retried on a new session)
  ResidentAdvisorUpstreamError a transport failure, a 5xx, an answer that is
                               not JSON, a GraphQL error that left no data
                               (retried on a new session)
  ResidentAdvisorNotFound      the record's root came back null (the site
                               answers HTTP 200 {"data": {"event": null}}),
                               or the id does not fit the site's id type
  ResidentAdvisorBadRequest    the site refused a value this package sent

A GraphQL answer may carry data AND errors (one field of one row refused):
the data is returned and the errors are printed, so one bad field never
costs the caller the rest of the record.
"""
import threading

import config
import egress
import fastjson
from resident_advisor import queries
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import pages, retry, sessions

SITE = "https://ra.co"
GRAPHQL_URL = SITE + "/graphql"
IMPERSONATE = "chrome"
TIMEOUT = 30            # the slowest call seen is 4.3 s (every promoter of Berlin, 2026-12-04)
LIST_TIMEOUT = 60       # a page of 100 full event records, or every venue / promoter of an area

# The headers of the page's own GraphQL call (samples/calls/p2-03-ra_graphql.request.json,
# 2026-12-03). The session adds user-agent, sec-ch-ua*, accept-language and
# accept-encoding; `referer` is the page that would make the call.
GRAPHQL_HEADERS = {
    "accept": "*/*",
    "content-type": "application/json",
    "origin": SITE,
    "priority": "u=1, i",
    "ra-content-language": "en",
    "sec-ch-device-memory": "32",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

NO_PROMO_CODES = []     # the page sends an empty list; a null makes the ticket service answer an error


class ResidentAdvisorUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unreadable answer: retryable."""


class ResidentAdvisorBlocked(ResidentAdvisorUpstreamError, Blocked):
    """The site refused the call (403 / 429 / a human check): retried on a new session."""


class ResidentAdvisorBadRequest(BadRequest):
    """The site refused a value: never retried."""


class ResidentAdvisorNotFound(NotFound):
    """No such record: never retried."""


# ---- session -------------------------------------------------------------------------

_local = threading.local()


def _session():
    return sessions.thread_session(
        _local, lambda: egress.exit_session(config.RESIDENT_ADVISOR_EXIT, impersonate=IMPERSONATE))


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection."""
    sessions.drop(_local)


def _on_failure(error):
    _drop_session()
    print(f"resident-advisor: attempt failed: {error}")


def _retrying(fn):
    """fn() under the shared retry policy: ResidentAdvisorUpstreamError only
    (Blocked included), each retry on a fresh session; BadRequest and
    NotFound surface at once."""
    return retry.run(fn, config, ResidentAdvisorUpstreamError, _on_failure)


# ---- the GraphQL call ----------------------------------------------------------------

# The service's messages for an id it cannot read as a number of its id type
# ("Unable to convert the value of the argument `id` to `System.Int32`").
_NOT_AN_ID = "Unable to convert the value of the argument"
# What it says for a page size or a list limit above its own.
_OVER_LIMIT = "must not be greater than"


def _operation_name(query):
    """'query GET_VENUE($id: ID!) {' -> 'GET_VENUE'."""
    return query.split("(", 1)[0].split("{", 1)[0].split()[1]


def _raise_for(errors, label):
    """The service's `errors` of an answer with no data -> the exception."""
    messages = [str(error.get("message") or "") for error in errors if isinstance(error, dict)]
    text = "; ".join(m for m in messages if m)[:300]
    if any(_NOT_AN_ID in message for message in messages):
        raise ResidentAdvisorNotFound(f"{label}: no such record on ra.co")
    if any(_OVER_LIMIT in message for message in messages):
        raise ResidentAdvisorBadRequest(f"{label}: {text}")
    raise ResidentAdvisorUpstreamError(f"{label}: the site answered an error: {text or 'no message'}")


def graphql(query, variables, label, referer="/events", timeout=TIMEOUT):
    """POST one document -> the answer's `data` dict. `referer` is the path
    of the page that makes this call on the site."""
    name = _operation_name(query)
    body = fastjson.dumps({"operationName": name, "variables": variables or {}, "query": query})
    headers = {**GRAPHQL_HEADERS, "referer": SITE + referer}

    def once():
        try:
            resp = _session().request("POST", GRAPHQL_URL, headers=headers, data=body, timeout=timeout,
                                      allow_redirects=False)
        except Exception as e:
            raise ResidentAdvisorUpstreamError(f"{label}: request failed: {type(e).__name__}: {e}")
        status = resp.status_code
        if status in (403, 429) or pages.is_challenged(status, resp.headers, resp.text if status >= 400 else ""):
            raise ResidentAdvisorBlocked(f"HTTP {status} for {label}")
        if status >= 500:
            raise ResidentAdvisorUpstreamError(f"HTTP {status} for {label}")
        try:
            answer = fastjson.loads(resp.content)
        except ValueError:
            # DataDome's challenge answers HTML, or {"url": "https://geo.captcha-delivery.com/..."}.
            raise ResidentAdvisorBlocked(f"{label}: HTTP {status}, not JSON: {resp.text[:120]!r}")
        if not isinstance(answer, dict) or ("data" not in answer and "errors" not in answer):
            if isinstance(answer, dict) and "captcha-delivery" in str(answer.get("url") or ""):
                raise ResidentAdvisorBlocked(f"{label}: HTTP {status}, the site's human check")
            raise ResidentAdvisorUpstreamError(f"{label}: HTTP {status}, not a GraphQL answer: {resp.text[:120]!r}")
        data, errors = answer.get("data"), answer.get("errors") or []
        if not isinstance(data, dict):
            _raise_for(errors, label)
        if errors:
            paths = sorted({".".join(str(step) for step in (error.get("path") or [])) for error in errors
                            if isinstance(error, dict)})
            if all(value is None for value in data.values()):
                _raise_for(errors, label)
            print(f"resident-advisor: {label}: {len(errors)} field error(s) in a partial answer: {paths[:5]}")
        return data

    return _retrying(once)


def _record(data, root, label):
    """The record under `root`, or ResidentAdvisorNotFound when the site
    answered null for it."""
    record = data.get(root)
    if not isinstance(record, dict):
        raise ResidentAdvisorNotFound(f"{label}: no such record on ra.co")
    return record


# ---- events --------------------------------------------------------------------------

def fetch_event(event_id):
    """One event's full record."""
    label = f"event {event_id}"
    data = graphql(queries.EVENT_DETAIL, {"id": str(event_id), "promoCodes": NO_PROMO_CODES}, label,
                   referer=f"/events/{event_id}")
    return _record(data, "event", label)


def fetch_events_by_ids(event_ids):
    """The full records of up to 100 events in one call. The site answers
    them in its own order and leaves out an id it does not know."""
    data = graphql(queries.EVENTS_BY_IDS, {"ids": [str(i) for i in event_ids], "promoCodes": NO_PROMO_CODES},
                   f"{len(event_ids)} events by id", timeout=LIST_TIMEOUT)
    return [row for row in data.get("events") or [] if isinstance(row, dict)]


def fetch_event_listings(filters, sort, page, page_size, referer="/events"):
    """One page of the events search -> {"data": [{id, listingDate, event}],
    "totalResults", "filterOptions"}. A page past the end has no rows."""
    variables = {"filters": filters, "filterOptions": {"genre": True, "eventType": True},
                 "page": page, "pageSize": page_size, "sort": sort, "promoCodes": NO_PROMO_CODES}
    data = graphql(queries.EVENT_LISTINGS, variables, f"events search page {page}", referer=referer,
                   timeout=LIST_TIMEOUT)
    return data.get("eventListings") or {}


def fetch_profile_events(filters, sort_field, sort_order, page, page_size, aggregations, referer):
    """One page of the events of a venue, an artist or a promoter ->
    {"data": [events], "totalResults", "aggregations"}. `filters` is the
    site's own list ([{"type": "CLUB", "value": "5031"}, ...]). A page past
    the end answers "data": null."""
    variables = {"indices": ["EVENT"], "aggregations": aggregations, "filters": filters, "pageSize": page_size,
                 "page": page, "sortField": sort_field, "sortOrder": sort_order, "promoCodes": NO_PROMO_CODES}
    data = graphql(queries.PROFILE_EVENTS, variables, f"events list page {page}", referer=referer,
                   timeout=LIST_TIMEOUT)
    return data.get("listing") or {}


# ---- venues --------------------------------------------------------------------------

def fetch_venue(venue_id):
    label = f"venue {venue_id}"
    data = graphql(queries.VENUE, {"id": str(venue_id)}, label, referer=f"/clubs/{venue_id}")
    return _record(data, "venue", label)


def fetch_venues(area_id, order_by, closed, limit=None):
    """The venues of an area: every open one (closed=False) or every closed
    one (closed=True) in one answer when order_by is ALPHABETICAL; the site
    serves at most 20 for POPULAR."""
    variables = {"areaId": str(area_id), "orderBy": order_by, "closed": closed}
    if limit:
        variables["limit"] = limit
    data = graphql(queries.VENUES, variables, f"venues of area {area_id}", referer="/clubs", timeout=LIST_TIMEOUT)
    return [row for row in data.get("venues") or [] if isinstance(row, dict)]


def fetch_venue_name(venue_id):
    """Who a venue is (id, name, link): the head of its event list."""
    label = f"venue {venue_id}"
    data = graphql(queries.VENUE_NAME, {"id": str(venue_id)}, label, referer=f"/clubs/{venue_id}")
    return _record(data, "venue", label)


# ---- artists -------------------------------------------------------------------------

def fetch_artist(slug=None, artist_id=None):
    """An artist by the slug of its page (/dj/<slug>) or by id."""
    label = f"artist {slug or artist_id}"
    variables = {"slug": slug} if slug else {"id": str(artist_id)}
    data = graphql(queries.ARTIST, variables, label, referer=f"/dj/{slug}" if slug else "/dj")
    return _record(data, "artist", label)


def fetch_artist_name(slug=None, artist_id=None):
    """Who an artist is (id, name, slug, link), by slug or by id."""
    label = f"artist {slug or artist_id}"
    variables = {"slug": slug} if slug else {"id": str(artist_id)}
    data = graphql(queries.ARTIST_NAME, variables, label, referer=f"/dj/{slug}" if slug else "/dj")
    return _record(data, "artist", label)


# ---- promoters -----------------------------------------------------------------------

def fetch_promoter(promoter_id):
    label = f"promoter {promoter_id}"
    data = graphql(queries.PROMOTER, {"id": str(promoter_id)}, label, referer=f"/promoters/{promoter_id}")
    return _record(data, "promoter", label)


def fetch_promoters(area_id, order_by, limit=None):
    """The promoters of an area: all of them in one answer when order_by is
    ALPHABETICAL; the site serves at most 20 for POPULAR."""
    variables = {"areaId": str(area_id), "orderBy": order_by}
    if limit:
        variables["limit"] = limit
    data = graphql(queries.PROMOTERS, variables, f"promoters of area {area_id}", referer="/promoters",
                   timeout=LIST_TIMEOUT)
    return [row for row in data.get("promoters") or [] if isinstance(row, dict)]


def fetch_promoter_name(promoter_id):
    """Who a promoter is (id, name, link): the head of its event list."""
    label = f"promoter {promoter_id}"
    data = graphql(queries.PROMOTER_NAME, {"id": str(promoter_id)}, label, referer=f"/promoters/{promoter_id}")
    return _record(data, "promoter", label)


# ---- labels --------------------------------------------------------------------------

def fetch_label(label_id):
    label = f"label {label_id}"
    data = graphql(queries.LABEL, {"id": str(label_id)}, label, referer=f"/labels/{label_id}")
    return _record(data, "label", label)


# ---- search and the reference lists --------------------------------------------------

def fetch_search(term, indices, limit):
    """The site search over the given indices (ARTIST, CLUB, PROMOTER, LABEL,
    EVENT, AREA); it serves at most 20 rows."""
    data = graphql(queries.SEARCH, {"searchTerm": term, "indices": indices, "limit": limit},
                   f"search {term!r}", referer="/")
    return [row for row in data.get("search") or [] if isinstance(row, dict)]


def fetch_locations():
    """Every country with its areas and their sub-areas."""
    data = graphql(queries.LOCATIONS, {}, "locations", timeout=LIST_TIMEOUT)
    return [row for row in data.get("countries") or [] if isinstance(row, dict)]


def fetch_genres():
    data = graphql(queries.GENRES, {}, "genres", referer="/music")
    return [row for row in data.get("genres") or [] if isinstance(row, dict)]
