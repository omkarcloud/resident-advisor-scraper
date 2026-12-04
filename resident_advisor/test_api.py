"""Offline tests for the transport's reading of the site's answers
(resident_advisor/fetch.py) and the endpoint logic (resident_advisor/api.py),
with the network and the cache replaced by fakes (the answers are the
fixtures). What only the hosted service adds (website contacts, the route
block, the exit) is tested in test_website_contacts.py.

    python -m pytest resident_advisor/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from resident_advisor import api, cache_config, fetch, parsers, queries, refs, schemas  # noqa: E402
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    path = os.path.join(FX, name)
    if os.path.exists(path + ".json.gz"):
        with gzip.open(path + ".json.gz", "rt", encoding="utf-8") as f:
            return json.load(f)
    with open(path + ".json", encoding="utf-8") as f:
        return json.load(f)


# ---- the transport -------------------------------------------------------------------

class Answer:
    def __init__(self, status=200, body="", headers=None):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content = self.text.encode()
        self.headers = headers or {}


class Wire:
    """A session whose answers are queued; it records what was sent."""

    def __init__(self, monkeypatch, *answers):
        self.answers = list(answers)
        self.sent = []
        self.dropped = 0
        monkeypatch.setattr(fetch, "_session", lambda: self)
        monkeypatch.setattr(fetch, "_drop_session", self._drop)
        monkeypatch.setattr(fetch.retry.time, "sleep", lambda seconds: None)

    def _drop(self):
        self.dropped += 1

    def request(self, method, url, headers=None, data=None, timeout=None, allow_redirects=True):
        self.sent.append({"method": method, "url": url, "headers": headers, "body": json.loads(data),
                          "timeout": timeout, "allow_redirects": allow_redirects})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_error_classes_follow_the_shared_taxonomy():
    assert issubclass(fetch.ResidentAdvisorBlocked, Blocked) and issubclass(fetch.ResidentAdvisorBlocked, UpstreamError)
    assert issubclass(fetch.ResidentAdvisorBlocked, fetch.ResidentAdvisorUpstreamError)
    assert issubclass(fetch.ResidentAdvisorBadRequest, BadRequest) and issubclass(fetch.ResidentAdvisorNotFound, NotFound)
    assert not issubclass(fetch.ResidentAdvisorNotFound, UpstreamError)
    assert not issubclass(fetch.ResidentAdvisorBadRequest, UpstreamError)


def test_every_document_names_its_operation():
    names = {name: fetch._operation_name(getattr(queries, name)) for name in dir(queries)
             if name.isupper() and isinstance(getattr(queries, name), str)
             and getattr(queries, name).lstrip().startswith("query")}
    assert names["EVENT_DETAIL"] == "GET_EVENT_DETAIL" and names["PROFILE_EVENTS"] == "GET_DEFAULT_EVENTS_LISTING"
    assert len(names) >= 15 and all(name.isupper() or "_" in name for name in names.values())


def test_no_document_asks_for_what_a_visitor_is_refused():
    """One refused field costs the record (viewCount nulls the whole event);
    the two fields kept back for the owner's decision are not asked either."""
    text = " ".join(value for name, value in vars(queries).items() if name.isupper() and isinstance(value, str))
    for refused in ("viewCount", "ticketNotificationSubscriptionsCount", "queues", "presale {", "priceWholesale",
                    "totalAllocated", "feePercentage", "vatNumber", "paymentExclusionType", "userTicketsCount"):
        assert refused not in text, refused
    assert "admin { id username contentUrl }" in " ".join(text.split()) or "admin {" in text
    admin = text.split("admin {", 1)[1].split("}", 1)[0]
    assert "name" not in admin.split()                     # the admin's real name: the page shows the username only
    assert "user {" not in text                            # the account behind a promoter


def test_graphql_posts_one_document_as_the_page_does(monkeypatch):
    wire = Wire(monkeypatch, Answer(body=fixture("venue_name")))
    assert fetch.fetch_venue_name("5031") == fixture("venue_name")["data"]["venue"]
    sent = wire.sent[0]
    assert (sent["method"], sent["url"], sent["allow_redirects"]) == ("POST", "https://ra.co/graphql", False)
    # the small "who is this" documents carry the operation name of the page's own call
    assert sent["body"] == {"operationName": "GET_VENUE", "variables": {"id": "5031"}, "query": queries.VENUE_NAME}
    headers = sent["headers"]
    assert headers["referer"] == "https://ra.co/clubs/5031" and headers["origin"] == "https://ra.co"
    assert headers["content-type"] == "application/json" and headers["ra-content-language"] == "en"
    assert "accept-language" not in headers and "user-agent" not in headers      # the session's own
    assert "cookie" not in headers and "authorization" not in headers


def test_a_null_record_is_not_found_at_once(monkeypatch):
    for name, call in (("event_not_found", lambda: fetch.fetch_event("99999999")),
                       ("venue_not_found", lambda: fetch.fetch_venue("99999999")),
                       ("artist_not_found", lambda: fetch.fetch_artist(slug="nosuchartistxyz")),
                       ("promoter_not_found", lambda: fetch.fetch_promoter("99999999")),
                       ("label_not_found", lambda: fetch.fetch_label("99999999"))):
        wire = Wire(monkeypatch, Answer(body=fixture(name)))
        with pytest.raises(fetch.ResidentAdvisorNotFound) as e:
            call()
        assert "no such record on ra.co" in str(e.value) and len(wire.sent) == 1 and wire.dropped == 0


def test_an_id_the_site_cannot_read_is_not_found(monkeypatch):
    wire = Wire(monkeypatch, Answer(body=fixture("event_id_not_a_number")))
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        fetch.fetch_event("99999999999")
    assert len(wire.sent) == 1


def test_a_limit_the_site_refuses_is_a_bad_request(monkeypatch):
    wire = Wire(monkeypatch, Answer(body={"errors": [{"message": "Limit must not be greater than 100"}]}))
    with pytest.raises(fetch.ResidentAdvisorBadRequest) as e:
        fetch.fetch_event_listings({}, {}, 1, 200)
    assert "must not be greater than 100" in str(e.value) and len(wire.sent) == 1


def test_a_refused_call_is_retried_on_a_fresh_session(monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    wire = Wire(monkeypatch, Answer(403, "<html>blocked</html>"), Answer(429, ""), Answer(body=fixture("genres")))
    assert len(fetch.fetch_genres()) == len(fixture("genres")["data"]["genres"])
    assert len(wire.sent) == 3 and wire.dropped == 2


def test_the_human_check_in_place_of_json_is_a_block(monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 1)
    for answer in (Answer(200, "<html><head><title>ra.co</title></head></html>"),
                   Answer(200, {"url": "https://geo.captcha-delivery.com/captcha/?initialCid=x"})):
        Wire(monkeypatch, answer)
        with pytest.raises(fetch.ResidentAdvisorBlocked):
            fetch.fetch_genres()


def test_transport_failures_run_out_of_retries(monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 2)
    wire = Wire(monkeypatch, ConnectionError("reset"), Answer(502, "bad gateway"))
    with pytest.raises(fetch.ResidentAdvisorUpstreamError) as e:
        fetch.fetch_genres()
    assert "HTTP 502" in str(e.value) and not isinstance(e.value, Blocked)
    assert len(wire.sent) == 2 and wire.dropped == 2


def test_an_error_with_no_data_is_retryable(monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 1)
    for body in ({"errors": [{"message": "Internal server error"}]},
                 {"data": {"event": None}, "errors": [{"message": "Not authorized", "path": ["event", "viewCount"]}]},
                 {"something": "else"}):
        Wire(monkeypatch, Answer(body=body))
        with pytest.raises(fetch.ResidentAdvisorUpstreamError) as e:
            fetch.fetch_event("2570959")
        assert not isinstance(e.value, Blocked)


def test_a_partial_answer_keeps_its_data(monkeypatch, capsys):
    body = {"data": {"venue": {"id": "5031", "name": "Berghain", "contentUrl": "/clubs/5031"}},
            "errors": [{"message": "Not authorized", "path": ["venue", "phone"]}]}
    Wire(monkeypatch, Answer(body=body))
    assert fetch.fetch_venue("5031")["name"] == "Berghain"
    assert "1 field error(s) in a partial answer: ['venue.phone']" in capsys.readouterr().out


def test_what_each_call_sends(monkeypatch):
    wire = Wire(monkeypatch, *[Answer(body={"data": {}}) for _ in range(9)])
    fetch.fetch_events_by_ids(["1", 2])
    fetch.fetch_event_listings({"areas": {"eq": 34}}, {"listingDate": {"order": "ASCENDING"}}, 2, 100,
                               referer="/events/de/berlin")
    fetch.fetch_profile_events([{"type": "CLUB", "value": "5031"}], "DATE", "ASCENDING", 1, 100, ["YEAR"], "/clubs/5031")
    fetch.fetch_venues("34", "ALPHABETICAL", False)
    fetch.fetch_venues("34", "POPULAR", False, limit=20)
    fetch.fetch_promoters("34", "ALPHABETICAL")
    fetch.fetch_search("berghain", ["CLUB"], 20)
    assert fetch.fetch_locations() == [] and fetch.fetch_genres() == []
    sent = [(call["body"]["operationName"], call["body"]["variables"]) for call in wire.sent]
    assert sent[0][1] == {"ids": ["1", "2"], "promoCodes": []}
    assert sent[1][1] == {"filters": {"areas": {"eq": 34}}, "filterOptions": {"genre": True, "eventType": True},
                          "page": 2, "pageSize": 100, "sort": {"listingDate": {"order": "ASCENDING"}}, "promoCodes": []}
    assert wire.sent[1]["headers"]["referer"] == "https://ra.co/events/de/berlin"
    assert sent[2][1] == {"indices": ["EVENT"], "aggregations": ["YEAR"], "filters": [{"type": "CLUB", "value": "5031"}],
                          "pageSize": 100, "page": 1, "sortField": "DATE", "sortOrder": "ASCENDING", "promoCodes": []}
    assert sent[3][1] == {"areaId": "34", "orderBy": "ALPHABETICAL", "closed": False}
    assert sent[4][1] == {"areaId": "34", "orderBy": "POPULAR", "closed": False, "limit": 20}
    assert sent[5][1] == {"areaId": "34", "orderBy": "ALPHABETICAL"}
    assert sent[6][1] == {"searchTerm": "berghain", "indices": ["CLUB"], "limit": 20}
    assert wire.sent[1]["timeout"] == fetch.LIST_TIMEOUT and wire.sent[6]["timeout"] == fetch.TIMEOUT


def test_an_artist_is_asked_by_slug_or_by_id_never_both(monkeypatch):
    wire = Wire(monkeypatch, Answer(body=fixture("artist_name")), Answer(body=fixture("artist_name")))
    fetch.fetch_artist_name(slug="benklock")
    fetch.fetch_artist_name(artist_id="966")
    assert wire.sent[0]["body"]["variables"] == {"slug": "benklock"}
    assert wire.sent[1]["body"]["variables"] == {"id": "966"}


# ---- the endpoints -------------------------------------------------------------------

class FakeCache:
    """cache.cached_call's contract in memory: keyed on (namespace, params)."""

    def __init__(self):
        self.rows = {}
        self.ttls = {}

    def __call__(self, namespace, data, fn, ttl, cache=True, refresh=False):
        key = (namespace, json.dumps(data, sort_keys=True))
        self.ttls[namespace] = ttl
        if key not in self.rows:
            self.rows[key] = fn(**data)
        return self.rows[key]


class Site:
    """The site's calls, answering from the fixtures and recording what was asked."""

    VENUES = {"5031": "venue"}
    PROMOTERS = {"8711": "promoter_tresor"}

    def __init__(self, monkeypatch):
        self.calls = []
        self.listings = fixture("event_listings_berlin")["data"]["eventListings"]
        self.profile_events = fixture("venue_events_upcoming")["data"]["listing"]
        for name in ("fetch_event", "fetch_events_by_ids", "fetch_event_listings", "fetch_profile_events",
                     "fetch_venue", "fetch_venue_name", "fetch_venues", "fetch_artist", "fetch_artist_name",
                     "fetch_promoter", "fetch_promoter_name", "fetch_promoters", "fetch_label", "fetch_search",
                     "fetch_locations", "fetch_genres"):
            monkeypatch.setattr(fetch, name, getattr(self, name))
        self.cache = FakeCache()
        monkeypatch.setattr(api, "cached_call", self.cache)
        monkeypatch.setattr(api, "_MEMO", {})

    def named(self, name):
        return [call for call in self.calls if call[0] == name]

    def fetch_event(self, event_id):
        self.calls.append(("event", event_id))
        if event_id != "2570959":
            raise fetch.ResidentAdvisorNotFound(f"event {event_id}: no such record on ra.co")
        return fixture("event_new_ticketing")["data"]["event"]

    def fetch_events_by_ids(self, event_ids):
        self.calls.append(("events_by_ids", list(event_ids)))
        rows = fixture("events_by_ids")["data"]["events"]
        return [row for row in rows if row["id"] in event_ids]

    def fetch_event_listings(self, filters, sort, page, page_size, referer="/events"):
        self.calls.append(("listings", filters, sort, page, page_size, referer))
        return self.listings

    def fetch_profile_events(self, filters, sort_field, sort_order, page, page_size, aggregations, referer):
        self.calls.append(("profile_events", filters, sort_field, sort_order, page, page_size, aggregations, referer))
        return self.profile_events

    def fetch_venue(self, venue_id):
        self.calls.append(("venue", venue_id))
        if venue_id not in self.VENUES:
            raise fetch.ResidentAdvisorNotFound(f"venue {venue_id}: no such record on ra.co")
        return fixture(self.VENUES[venue_id])["data"]["venue"]

    def fetch_venue_name(self, venue_id):
        self.calls.append(("venue_name", venue_id))
        if venue_id not in self.VENUES:
            raise fetch.ResidentAdvisorNotFound(f"venue {venue_id}: no such record on ra.co")
        return fixture("venue_name")["data"]["venue"]

    def fetch_venues(self, area_id, order_by, closed, limit=None):
        self.calls.append(("venues", area_id, order_by, closed, limit))
        if closed:
            return fixture("venues_berlin_closed")["data"]["venues"]
        return fixture("venues_berlin_popular")["data"]["venues"]

    def fetch_artist(self, slug=None, artist_id=None):
        self.calls.append(("artist", slug, artist_id))
        if slug != "benklock" and artist_id != "966":
            raise fetch.ResidentAdvisorNotFound(f"artist {slug or artist_id}: no such record on ra.co")
        return fixture("artist")["data"]["artist"]

    def fetch_artist_name(self, slug=None, artist_id=None):
        self.calls.append(("artist_name", slug, artist_id))
        if slug != "benklock" and artist_id != "966":
            raise fetch.ResidentAdvisorNotFound(f"artist {slug or artist_id}: no such record on ra.co")
        return fixture("artist_name")["data"]["artist"]

    def fetch_promoter(self, promoter_id):
        self.calls.append(("promoter", promoter_id))
        if promoter_id not in self.PROMOTERS:
            raise fetch.ResidentAdvisorNotFound(f"promoter {promoter_id}: no such record on ra.co")
        return fixture(self.PROMOTERS[promoter_id])["data"]["promoter"]

    def fetch_promoter_name(self, promoter_id):
        self.calls.append(("promoter_name", promoter_id))
        if promoter_id not in self.PROMOTERS:
            raise fetch.ResidentAdvisorNotFound(f"promoter {promoter_id}: no such record on ra.co")
        return fixture("promoter_name")["data"]["promoter"]

    def fetch_promoters(self, area_id, order_by, limit=None):
        self.calls.append(("promoters", area_id, order_by, limit))
        return fixture("promoters_berlin_popular")["data"]["promoters"]

    def fetch_label(self, label_id):
        self.calls.append(("label", label_id))
        if label_id != "1":
            raise fetch.ResidentAdvisorNotFound(f"label {label_id}: no such record on ra.co")
        return fixture("label")["data"]["label"]

    def fetch_search(self, term, indices, limit):
        self.calls.append(("search", term, list(indices), limit))
        if indices == ["AREA"]:
            return fixture("search_areas")["data"]["search"] if term.lower().startswith("lon") else []
        return fixture("search_berghain")["data"]["search"]

    def fetch_locations(self):
        self.calls.append(("locations",))
        return fixture("locations")["data"]["countries"]

    def fetch_genres(self):
        self.calls.append(("genres",))
        return fixture("genres")["data"]["genres"]


@pytest.fixture
def site(monkeypatch):
    return Site(monkeypatch)


def load(schema, **query):
    return schema().load(query)


# ---- places ---------------------------------------------------------------------------

def test_a_location_in_every_form_is_the_same_area(site):
    for value in ("34", "de/berlin", "https://ra.co/events/de/berlin", "https://ra.co/clubs/de/berlin", "Berlin", "berlin"):
        place = api._place(refs.resolve_location(value))
        assert (place["type"], place["area_id"], place["slug"], place["area_ids"]) == ("area", "34", "de/berlin", [34]), value
        assert place["country"]["code"] == "DE" and place["timezone"] == "Europe/Berlin"
    assert len(site.named("locations")) == 1                 # the tree is read once and kept


def test_a_name_the_site_writes_longer_is_the_largest_area_that_starts_with_it(site):
    assert api._place(refs.resolve_location("New York"))["slug"] == "us/newyorkcity"
    assert api._place(refs.resolve_location("san fran"))["slug"] == "us/sanfrancisco"
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api._place(refs.resolve_location("ber"))             # too short to guess from


def test_a_country_is_all_its_areas(site):
    for value in ("de", "DE", "de/all", "germany", "Germany", "https://ra.co/events/de/all", "deu"):
        place = api._place(refs.resolve_location(value))
        assert (place["type"], place["name"], place["area_id"]) == ("country", "Germany", None), value
        assert 34 in place["area_ids"] and len(place["area_ids"]) > 10
    assert "area_ids" not in api._public_place(place)


def test_the_iso_code_of_a_country_the_site_writes_another_way(site):
    assert api._place(refs.resolve_location("gb"))["name"] == "United Kingdom"
    assert api._place(refs.resolve_location("uk"))["name"] == "United Kingdom"
    assert api._place(refs.resolve_location("uk/london"))["area_id"] == "13"
    assert api._place(refs.resolve_location("tr"))["name"] in ("Turkey", "Türkiye")
    assert api._country_of("GB")["code"] == "UK" and api._country_of("united kingdom")["code"] == "UK"
    assert api._country_of("us")["name"] == "United States of America"


def test_a_country_slug_is_read_back_as_that_country(site):
    """The site's code of Bahrain (ba) is the ISO code of Bosnia and that of Belize (bh) the ISO code of
    Bahrain, and a bare code is read the ISO way: the slug of these two is <code>/all."""
    countries = api.locations_list()["countries"]
    for country in countries:
        place = api._place(refs.resolve_location(api._country_place(country)["slug"]))
        assert (place["type"], place["country"]["id"]) == ("country", country["id"]), country["name"]
    slugs = {country["name"]: api._country_place(country)["slug"] for country in countries}
    assert (slugs["Germany"], slugs["United Kingdom"], slugs["Bahrain"], slugs["Belize"]) == ("de", "uk", "ba/all", "bh/all")
    rows = api.locations_search(**load(schemas.LocationsSearchSchema, query="bahr"))["locations"]
    assert [row["slug"] for row in rows if row["type"] == "country"] == ["ba/all"]


def test_a_place_the_site_does_not_have_is_a_404(site):
    for value, says in (("32000", "No area with id 32000"), ("zz", "No country 'zz'"),
                        ("de/atlantis", "No area 'atlantis' in Germany"), ("atlantis", "No place 'atlantis'")):
        with pytest.raises(fetch.ResidentAdvisorNotFound) as e:
            api._place(refs.resolve_location(value))
        assert says in str(e.value) and "/resident-advisor/locations/" in str(e.value)
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api._country_of("atlantis")


def test_a_genre_by_slug_or_name(site):
    assert api._genre_slug("techno") == "techno" and api._genre_slug("Techno") == "techno"
    assert api._genre_slug("Drum & Bass") == "drumandbass" or api._genre_slug("Drum & Bass") == "drumbass"
    assert api._genre_slug("tech-house") == "techhouse" and api._genre_slug("Tech House") == "techhouse"
    with pytest.raises(fetch.ResidentAdvisorNotFound) as e:
        api._genre_slug("polka")
    assert "/resident-advisor/genres/list" in str(e.value)
    assert len(site.named("genres")) == 1


# ---- events/search --------------------------------------------------------------------

def test_events_search_of_an_area(site):
    out = api.events_search(**load(schemas.EventsSearchSchema, location="de/berlin", date_from="2026-12-04",
                                   date_to="2026-12-11", genre="Techno", event_type="club_night", picks_only="true",
                                   query="klub", sort="popular", page="2"))
    _, filters, sort, page, page_size, referer = site.named("listings")[0]
    assert filters == {"listingDate": {"gte": "2026-12-04", "lte": "2026-12-11"}, "areas": {"eq": 34},
                       "genre": {"any": ["techno"]}, "eventType": {"eq": 1}, "isPick": {"eq": True},
                       "title": {"value": "klub"}}
    assert sort == refs.EVENT_SORTS["popular"] and (page, page_size, referer) == (2, 100, "/events/de/berlin")
    assert list(out) == ["location", "date_from", "date_to", "genre", "event_type", "sort", "facets", "is_truncated",
                         "pagination", "events"]
    assert out["location"]["slug"] == "de/berlin" and "area_ids" not in out["location"]
    assert (out["genre"], out["event_type"], out["sort"]) == ("techno", "club_night", "popular")
    total = site.listings["totalResults"]
    assert out["pagination"] == {"page": 2, "items_per_page": 100, "total_pages": -(-total // 100), "total_count": total}
    assert out["is_truncated"] is False and len(out["events"]) == len(site.listings["data"])
    assert out["events"][0]["listing_date"] and out["events"][0]["id"] and out["events"][0]["venue"]
    assert out["facets"]["genres"] and out["facets"]["event_types"]


def test_events_search_of_a_country_the_world_and_a_point(site):
    api.events_search(**load(schemas.EventsSearchSchema, location="gb", date_from="2026-12-04"))
    filters, referer = site.named("listings")[-1][1], site.named("listings")[-1][5]
    assert set(filters) == {"listingDate", "areas"} and 13 in filters["areas"]["any"] and referer == "/events"
    out = api.events_search(**load(schemas.EventsSearchSchema, date_from="2026-12-05"))
    assert site.named("listings")[-1][1] == {"listingDate": {"gte": "2026-12-05"}} and out["location"] is None
    api.events_search(**load(schemas.EventsSearchSchema, latitude="48.8566", longitude="2.3522", date_from="2026-12-06"))
    assert site.named("listings")[-1][1]["location"] == {"latitude": 48.8566, "longitude": 2.3522, "distance": "10km"}
    api.events_search(**load(schemas.EventsSearchSchema, latitude="48.8566", longitude="2.3522", radius_km="2.5",
                             date_from="2026-12-07"))
    assert site.named("listings")[-1][1]["location"]["distance"] == "2.5km"


def test_events_search_past_the_end_and_at_the_sites_depth(site):
    site.listings = fixture("event_listings_past_end")["data"]["eventListings"]
    out = api.events_search(**load(schemas.EventsSearchSchema, location="34", page="50"))
    assert out["events"] == [] and out["pagination"]["page"] == 50
    assert out["pagination"]["total_count"] == site.listings["totalResults"]
    site.listings = dict(fixture("event_listings_berlin")["data"]["eventListings"], totalResults=10000)
    out = api.events_search(**load(schemas.EventsSearchSchema, page="100"))
    assert out["is_truncated"] is True and out["pagination"]["total_pages"] == 100
    site.listings = dict(fixture("event_listings_none")["data"]["eventListings"])
    out = api.events_search(**load(schemas.EventsSearchSchema, query="zzzzqqqq"))
    assert out["events"] == [] and out["pagination"]["total_count"] == 0 and out["pagination"]["total_pages"] == 0


def test_events_search_is_cached_per_query(site):
    params = load(schemas.EventsSearchSchema, location="34", date_from="2026-12-04")
    assert api.events_search(**params) is api.events_search(**params)
    assert len(site.named("listings")) == 1 and site.cache.ttls["resident_advisor.events_search"] == cache_config.SEARCH_CACHE
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.events_search(**load(schemas.EventsSearchSchema, location="atlantis"))
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.events_search(**load(schemas.EventsSearchSchema, genre="polka"))
    assert len(site.named("listings")) == 1                  # an unknown place or genre never reaches the search


# ---- events/details, events/bulk ------------------------------------------------------

def test_events_details(site):
    out = api.events_details(**load(schemas.EventSchema, event="https://ra.co/events/2570959"))
    assert out == parsers.parse_event(fixture("event_new_ticketing")["data"]["event"])
    assert site.cache.ttls["resident_advisor.events_details"] == cache_config.EVENT_CACHE
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.events_details(**load(schemas.EventSchema, event="99999999"))


def test_events_bulk_keeps_the_callers_order_and_names_the_missing(site):
    known = [row["id"] for row in fixture("events_by_ids")["data"]["events"]]
    asked = [known[-1], "99999999", known[0]]
    out = api.events_bulk(**load(schemas.EventsBulkSchema, events=",".join(asked)))
    assert list(out) == ["requested_count", "found_count", "not_found", "events"]
    assert (out["requested_count"], out["found_count"], out["not_found"]) == (3, 2, ["99999999"])
    assert [event["id"] for event in out["events"]] == [known[-1], known[0]]
    assert site.named("events_by_ids") == [("events_by_ids", asked)]
    none = api.events_bulk(**load(schemas.EventsBulkSchema, events="99999998"))
    assert none == {"requested_count": 1, "found_count": 0, "not_found": ["99999998"], "events": []}


# ---- the events of a venue, an artist, a promoter -------------------------------------

def _filters(site):
    return site.named("profile_events")[-1][1]


def test_venues_events_default_is_upcoming_soonest_first(site, monkeypatch):
    monkeypatch.setattr(api, "_now", lambda: "2026-12-04T10:00:00.000Z")
    out = api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031"))
    call = site.named("profile_events")[0]
    assert call[1] == [{"type": "CLUB", "value": "5031"}, {"type": "DATERANGE", "value": '{"gte":"2026-12-04T10:00:00.000Z"}'}]
    assert call[2:] == ("DATE", "ASCENDING", 1, 100, ["YEAR"], "/clubs/5031")
    assert list(out) == ["venue", "period", "year", "sort", "years", "is_truncated", "pagination", "events"]
    assert out["venue"] == {"id": "5031", "name": "Berghain | Panorama Bar | Säule", "link": "https://ra.co/clubs/5031"}
    assert (out["period"], out["year"], out["sort"]) == ("upcoming", None, "date")
    total = site.profile_events["totalResults"]
    assert out["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": -(-total // 100), "total_count": total}
    assert len(out["events"]) == len(site.profile_events["data"]) and out["years"]


def test_profile_events_periods_years_and_sorts(site, monkeypatch):
    monkeypatch.setattr(api, "_now", lambda: "2026-12-04T10:00:00.000Z")
    out = api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031", period="past"))
    assert _filters(site)[1] == {"type": "DATERANGE", "value": '{"lt":"2026-12-04T10:00:00.000Z"}'}
    assert site.named("profile_events")[-1][2:4] == ("EVENTDATE", "DESCENDING") and out["sort"] == "date_desc"
    out = api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031", year="2019"))
    assert _filters(site) == [{"type": "CLUB", "value": "5031"}, {"type": "YEAR", "value": "2019"}]
    assert (out["period"], out["year"], out["sort"]) == ("all", 2019, "date")
    api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031", period="all", sort="popular", page="3"))
    assert _filters(site) == [{"type": "CLUB", "value": "5031"}]
    assert site.named("profile_events")[-1][2:5] == ("EVENTPOPULARITY", "DESCENDING", 3)
    api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031", period="upcoming", year="2027"))
    assert [f["type"] for f in _filters(site)] == ["CLUB", "DATERANGE", "YEAR"]


def test_the_events_of_an_unknown_profile_are_a_404_not_an_empty_list(site):
    site.profile_events = fixture("profile_events_unknown_venue")["data"]["listing"]
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.venues_events(**load(schemas.VenuesEventsSchema, venue="99999999"))
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.promoters_events(**load(schemas.PromotersEventsSchema, promoter="99999999"))
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.artists_events(**load(schemas.ArtistsEventsSchema, artist="nosuchartistxyz"))
    assert site.named("profile_events") == []
    out = api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031"))       # a venue with no events
    assert out["events"] == [] and out["pagination"]["total_count"] == 0 and out["venue"]["id"] == "5031"


def test_a_page_past_the_end_keeps_the_total(site):
    site.profile_events = fixture("profile_events_past_end")["data"]["listing"]
    out = api.venues_events(**load(schemas.VenuesEventsSchema, venue="5031", page="9"))
    assert out["events"] == [] and out["pagination"] == {"page": 9, "items_per_page": 100, "total_pages": 1, "total_count": 19}


def test_artists_events_turn_a_slug_into_the_artists_id(site, monkeypatch):
    monkeypatch.setattr(api, "_now", lambda: "2026-12-04T10:00:00.000Z")
    site.profile_events = fixture("artist_events_past_us")["data"]["listing"]
    out = api.artists_events(**load(schemas.ArtistsEventsSchema, artist="https://ra.co/dj/benklock", period="past", country="US"))
    call = site.named("profile_events")[0]
    assert call[1] == [{"type": "ARTIST", "value": "966"}, {"type": "DATERANGE", "value": '{"lt":"2026-12-04T10:00:00.000Z"}'},
                       {"type": "COUNTRY", "value": "us"}]
    assert call[6:] == (["YEAR", "COUNTRY"], "/dj/benklock")
    assert list(out) == ["artist", "period", "year", "country", "sort", "years", "countries", "is_truncated",
                         "pagination", "events"]
    assert out["artist"] == {"id": "966", "name": "Ben Klock", "slug": "benklock", "link": "https://ra.co/dj/benklock"}
    assert out["country"]["code"] == "US" and out["countries"] and out["years"]
    api.artists_events(**load(schemas.ArtistsEventsSchema, artist="966"))
    assert site.named("artist_name") == [("artist_name", "benklock", None), ("artist_name", None, "966")]
    api.artists_events(**load(schemas.ArtistsEventsSchema, artist="benklock", page="2"))
    assert len(site.named("artist_name")) == 2               # who the artist is: asked once, kept a week
    assert site.cache.ttls["resident_advisor.artist_name"] == cache_config.PROFILE_NAME_CACHE
    api.artists_events(**load(schemas.ArtistsEventsSchema, artist="benklock", country="gb"))
    assert _filters(site)[-1] == {"type": "COUNTRY", "value": "uk"}
    with pytest.raises(fetch.ResidentAdvisorNotFound):
        api.artists_events(**load(schemas.ArtistsEventsSchema, artist="benklock", country="atlantis"))


def test_promoters_events(site):
    out = api.promoters_events(**load(schemas.PromotersEventsSchema, promoter="https://ra.co/promoters/8711", period="all"))
    call = site.named("profile_events")[0]
    assert call[1] == [{"type": "PROMOTER", "value": "8711"}] and call[7] == "/promoters/8711"
    assert out["promoter"] == {"id": "8711", "name": "Tresor Club", "link": "https://ra.co/promoters/8711"}
    assert list(out) == ["promoter", "period", "year", "sort", "years", "is_truncated", "pagination", "events"]


# ---- venues/list, promoters/list ------------------------------------------------------

def test_venues_list(site):
    out = api.venues_list(**load(schemas.VenuesListSchema, location="berlin", sort="popular"))
    assert site.named("venues") == [("venues", "34", "POPULAR", False, 20)]
    assert list(out) == ["location", "sort", "count", "venues"] and out["count"] == len(out["venues"]) == 20
    assert out["location"]["area_id"] == "34"
    api.venues_list(**load(schemas.VenuesListSchema, location="34"))
    assert site.named("venues")[-1] == ("venues", "34", "ALPHABETICAL", False, None)
    out = api.venues_list(**load(schemas.VenuesListSchema, location="34", include_closed="true"))
    assert site.named("venues")[-2:] == [("venues", "34", "ALPHABETICAL", False, None), ("venues", "34", "ALPHABETICAL", True, None)]
    names = [(venue["name"] or "").strip().lower() for venue in out["venues"]]
    assert names == sorted(names) and any(venue["is_closed"] for venue in out["venues"])
    assert any(not venue["is_closed"] for venue in out["venues"])


def test_lists_are_by_area_not_by_country(site):
    with pytest.raises(fetch.ResidentAdvisorBadRequest) as e:
        api.venues_list(**load(schemas.VenuesListSchema, location="de"))
    assert "venues are listed by area, and Germany is a country" in str(e.value) and "for example de/berlin" in str(e.value)
    with pytest.raises(fetch.ResidentAdvisorBadRequest) as e:
        api.promoters_list(**load(schemas.PromotersListSchema, location="germany"))
    assert "promoters are listed by area" in str(e.value)
    assert site.named("venues") == [] and site.named("promoters") == []
    out = api.venues_list(**load(schemas.VenuesListSchema, location="is"))          # a country of one area is that area
    assert out["location"]["type"] == "area" and out["location"]["country"]["name"] == "Iceland"


def test_promoters_list(site):
    out = api.promoters_list(**load(schemas.PromotersListSchema, location="de/berlin", sort="popular"))
    assert site.named("promoters") == [("promoters", "34", "POPULAR", 20)]
    assert list(out) == ["location", "sort", "count", "promoters"] and out["count"] == len(out["promoters"])
    api.promoters_list(**load(schemas.PromotersListSchema, location="de/berlin"))
    assert site.named("promoters")[-1] == ("promoters", "34", "ALPHABETICAL", None)


# ---- search/all, locations ------------------------------------------------------------

def test_search_all(site):
    out = api.search_all(**load(schemas.SearchAllSchema, query="berghain"))
    assert site.named("search") == [("search", "berghain", ["ARTIST", "CLUB", "PROMOTER", "LABEL", "EVENT", "AREA"], 20)]
    assert list(out) == ["query", "types", "count", "results"] and out["count"] == len(out["results"]) > 0
    assert out["types"] is None                              # the caller's own filter: none given, every type searched
    out = api.search_all(**load(schemas.SearchAllSchema, query="berghain", types="venue,promoter"))
    assert site.named("search")[-1] == ("search", "berghain", ["CLUB", "PROMOTER"], 20)
    assert out["types"] == ["venue", "promoter"]


def test_locations_search_adds_the_countries_and_areas_of_the_tree(site):
    out = api.locations_search(**load(schemas.LocationsSearchSchema, query="lon"))
    assert site.named("search") == [("search", "lon", ["AREA"], 20)]
    london = out["locations"][0]
    assert list(london) == ["type", "name", "slug", "link", "area_id", "timezone", "population", "coordinates",
                            "events_count", "venues_count", "country"]
    assert (london["type"], london["slug"], london["area_id"], london["timezone"]) == ("area", "uk/london", "13", "Europe/London")
    assert len({(row["type"], row["area_id"], row["name"]) for row in out["locations"]}) == out["count"]
    out = api.locations_search(**load(schemas.LocationsSearchSchema, query="germ"))   # the site's search knows no country
    assert [row for row in out["locations"] if row["type"] == "country"][0]["slug"] == "de"
    assert api.locations_search(**load(schemas.LocationsSearchSchema, query="zzqq"))["locations"] == []


def test_locations_and_genres_lists(site):
    out = api.locations_list()
    assert list(out) == ["countries_count", "areas_count", "countries"]
    assert out["countries_count"] == len(out["countries"]) and out["areas_count"] == sum(c["areas_count"] for c in out["countries"])
    genres = api.genres_list()
    assert list(genres) == ["count", "genres"] and genres["count"] == len(genres["genres"])
    assert site.cache.ttls["resident_advisor.locations_list"] == cache_config.LOCATIONS_CACHE


# ---- the four profiles -----------------------------------------------------------------

def test_profiles_not_found(site):
    for call in (lambda: api.venues_details("99999999"), lambda: api.promoters_details("99999999"),
                 lambda: api.labels_details("99999999"), lambda: api.artists_details({"slug": "nosuchartistxyz"})):
        with pytest.raises(fetch.ResidentAdvisorNotFound):
            call()
    api.artists_details({"id": "966"})
    api.artists_details({"slug": "benklock"})
    assert site.named("artist")[-2:] == [("artist", None, "966"), ("artist", "benklock", None)]   # one lookup each
