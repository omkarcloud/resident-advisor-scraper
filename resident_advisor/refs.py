"""Reference resolvers, link builders and the choice tables for
/resident-advisor/*.

ONE param per input: each accepts a bare id OR the ra.co link of the thing.
Resolvers raise ValueError with a user-facing message (RefField turns it
into a 400). They read the value's form only; whether the record exists is
the site's answer (a 404).

Identifier shapes:
  * event      2570959            https://ra.co/events/2570959
  * venue      5031               https://ra.co/clubs/5031
  * artist     benklock           https://ra.co/dj/benklock   (the slug of the
               page; a bare number, 966, is the artist's id)
  * promoter   8711               https://ra.co/promoters/8711
  * label      1                  https://ra.co/labels/1
  * location   34 (an area id) | de/berlin | de (a country) | berlin |
               germany | https://ra.co/events/de/berlin (any ra.co link
               that names a place: /events, /clubs, /promoters, /guide)

The site's old residentadvisor.net links are read the same way.
"""
import re
import unicodedata
from urllib.parse import parse_qs, urlparse

SITE = "https://ra.co"
_HOSTS = ("ra.co", "residentadvisor.net")

_ID_RE = re.compile(r"^[0-9]{1,10}$")
_ARTIST_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
_PLACE_PART_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,59}$")

MAX_ID = 2147483647             # the site's ids are 32-bit; a larger one is refused as "no such record"
MAX_AREA_ID = 32767             # area ids are 16-bit
MAX_BULK_EVENTS = 100           # the site's own page size; 100 full records answer in about 3 s

# ---- choice tables -------------------------------------------------------------------

# events/search `event_type` -> eventType of the search's filter.
EVENT_TYPES = {"club_night": 1, "festival": 2, "day_party": 3}
EVENT_TYPE_OF = {value: name for name, value in EVENT_TYPES.items()}

# events/search `sort` -> the search's sort input. "date" is the site's
# own order: by day, then the most popular of the day first.
EVENT_SORTS = {
    "date": {"listingDate": {"order": "ASCENDING"}, "score": {"order": "DESCENDING"},
             "titleKeyword": {"order": "ASCENDING"}},
    "date_desc": {"listingDate": {"order": "DESCENDING"}, "score": {"order": "DESCENDING"},
                  "titleKeyword": {"order": "ASCENDING"}},
    "popular": {"interestedCount": {"order": "DESCENDING"}, "listingDate": {"order": "ASCENDING"}},
    "newest": {"eventDatePosted": {"order": "DESCENDING"}},
    "title": {"titleKeyword": {"order": "ASCENDING"}, "listingDate": {"order": "ASCENDING"}},
}

# venues/events, artists/events, promoters/events.
PERIODS = ("upcoming", "past", "all")
# `sort` there -> (sortField, sortOrder); the default follows the period
# (upcoming: soonest first; past: latest first), as the site's pages do.
PROFILE_EVENT_SORTS = {
    "date": ("DATE", "ASCENDING"),
    "date_desc": ("EVENTDATE", "DESCENDING"),
    "popular": ("EVENTPOPULARITY", "DESCENDING"),
}

# venues/list, promoters/list `sort` -> orderBy.
LIST_SORTS = {"alphabetical": "ALPHABETICAL", "popular": "POPULAR"}
POPULAR_LIMIT = 20              # the site answers no rows at all for a larger limit (21 -> 0 rows, 2026-12-03)

# search/all `types` -> the search index; and what the site calls a row's
# kind -> the public type.
SEARCH_TYPES = {"artist": "ARTIST", "venue": "CLUB", "promoter": "PROMOTER", "label": "LABEL",
                "event": "EVENT", "location": "AREA"}
SEARCH_TYPE_OF = {"ARTIST": "artist", "VENUE": "venue", "PROMOTER": "promoter", "LABEL": "label",
                  "UPCOMINGEVENT": "event", "PASTEVENT": "event", "AREA": "location", "COUNTRY": "location"}
SEARCH_LIMIT = 20               # the site answers no rows at all for a larger limit

# A two-letter code a caller writes the ISO way -> the code the site's
# links carry, where the two differ (the site's own list, 2026-12-04).
ISO_TO_SITE_COUNTRY = {"gb": "uk", "tr": "tk", "bh": "ba", "bz": "bh", "ba": "bih", "ni": "nu", "mf": "rn"}

# Path segments of a place link: /events/de/berlin, /clubs/de/berlin, ...
_PLACE_SECTIONS = ("events", "clubs", "promoters", "guide", "festivals")


# ---- links ---------------------------------------------------------------------------

def site_link(path):
    """'/events/2570959' -> 'https://ra.co/events/2570959'; a full link
    stays; None for none."""
    if not isinstance(path, str) or not path.strip():
        return None
    path = path.strip()
    if path.startswith(("http://", "https://")):
        return path
    return SITE + (path if path.startswith("/") else "/" + path)


def event_link(event_id):
    return f"{SITE}/events/{event_id}" if event_id else None


def events_link(country_code, area_slug=None):
    """The events page of an area or of a whole country."""
    if not country_code:
        return None
    return f"{SITE}/events/{country_code.lower()}/{area_slug or 'all'}"


def _as_url(value):
    """A pasted ra.co link as a parsed URL, or None when the value is not a
    link. A link to another site is a ValueError."""
    low = value.lower()
    if not low.startswith(("http://", "https://", "//", "www.", "ra.co/", "residentadvisor.net/")):
        return None
    url = value
    if low.startswith("//"):
        url = "https:" + url
    elif not low.startswith(("http://", "https://")):
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not any(host == site or host.endswith("." + site) for site in _HOSTS):
        raise ValueError("Must be a ra.co link.")
    return parsed


def _segments(parsed):
    """The path of a link as its parts, without a language prefix (/de/events/...
    is not used by the site, /events/de/berlin is a place)."""
    return [part for part in parsed.path.split("/") if part]


def _checked_id(value, what, maximum=MAX_ID):
    if int(value) < 1 or int(value) > maximum:
        raise ValueError(f"Must be {what} id (a number up to {maximum}) or its ra.co link.")
    return str(int(value))


def _resolve_numbered(value, section, old_page, what, example):
    """A bare id, /<section>/<id>, or the old site's <old_page>.aspx?<id> -> the id."""
    value = (value or "").strip()
    if _ID_RE.match(value):
        return _checked_id(value, what)
    parsed = _as_url(value)
    if parsed is not None:
        parts = _segments(parsed)
        if len(parts) >= 2 and parts[0].lower() == section and _ID_RE.match(parts[1]):
            return _checked_id(parts[1], what)
        if parts and parts[0].lower() == old_page + ".aspx":
            query = parse_qs(parsed.query)
            for candidate in query.get("id", []) + [parsed.query]:
                if _ID_RE.match(candidate):
                    return _checked_id(candidate, what)
        raise ValueError(f"Must be the ra.co link of {what} ({SITE}/{section}/{example}).")
    raise ValueError(f"Must be {what} id ({example}) or its ra.co link ({SITE}/{section}/{example}).")


def resolve_event(value):
    """Bare event id or a ra.co event link -> the event id."""
    return _resolve_numbered(value, "events", "event", "an event", "2570959")


def resolve_events(value):
    """'2570959, <link>, ...' -> the event ids, in order, repeats dropped."""
    parts = [part for part in re.split(r"[\s,]+", (value or "").strip()) if part]
    if not parts:
        raise ValueError("Must not be empty.")
    if len(parts) > MAX_BULK_EVENTS:
        raise ValueError(f"At most {MAX_BULK_EVENTS} events in one call ({len(parts)} given).")
    ids = []
    for part in parts:
        try:
            event_id = resolve_event(part)
        except ValueError:
            raise ValueError(f"'{part[:60]}' is not an event id (2570959) or a ra.co event link.")
        if event_id not in ids:
            ids.append(event_id)
    return ids


def resolve_venue(value):
    """Bare venue id or a ra.co venue link -> the venue id."""
    return _resolve_numbered(value, "clubs", "club", "a venue", "5031")


def resolve_promoter(value):
    """Bare promoter id or a ra.co promoter link -> the promoter id."""
    return _resolve_numbered(value, "promoters", "promoter", "a promoter", "8711")


def resolve_label(value):
    """Bare label id or a ra.co label link -> the label id."""
    return _resolve_numbered(value, "labels", "record-label", "a label", "1")


def resolve_artist(value):
    """An artist's slug, id or ra.co link -> {"slug"} | {"id"}.

    A bare number is an id; a link names the slug of the page, digits or
    not. The two are never tried one after the other: the site keeps an
    artist lookup under the bare value for some minutes whichever of the
    two asked, so a number that misses as a slug then hides the artist of
    that id (seen 2026-12-04: `slug: "966"` answered null, and `id: 966`
    answered null for the ten minutes after)."""
    value = (value or "").strip()
    parsed = _as_url(value)
    if parsed is not None:
        parts = _segments(parsed)
        if len(parts) >= 2 and parts[0].lower() == "dj" and _ARTIST_SLUG_RE.match(parts[1]):
            return {"slug": parts[1].lower()}
        raise ValueError(f"Must be the ra.co link of an artist ({SITE}/dj/benklock).")
    if _ID_RE.match(value):
        return {"id": _checked_id(value, "an artist")}
    if _ARTIST_SLUG_RE.match(value):
        return {"slug": value.lower()}
    raise ValueError(f"Must be an artist's slug (benklock), id (966) or ra.co link ({SITE}/dj/benklock).")


def site_country_code(code):
    """A country code as the site's links carry it: 'GB' -> 'uk', 'de' -> 'de'."""
    code = (code or "").strip().lower()
    return ISO_TO_SITE_COUNTRY.get(code, code)


def resolve_location(value):
    """A place as a caller may write it -> what to look up in the site's
    tree of countries and areas (api.py):

        34                              {"area_id": "34"}
        de/berlin                       {"country": "de", "area": "berlin"}
        https://ra.co/events/de/berlin  {"country": "de", "area": "berlin"}
        de | de/all                     {"country": "de"}
        berlin | germany | new york     {"name": "berlin"}
    """
    value = (value or "").strip()
    if _ID_RE.match(value):
        return {"area_id": _checked_id(value, "an area", MAX_AREA_ID)}
    parsed = _as_url(value)
    if parsed is not None:
        parts = _segments(parsed)
        if len(parts) >= 2 and parts[0].lower() in _PLACE_SECTIONS and re.fullmatch(r"[A-Za-z]{2,3}", parts[1]):
            value = "/".join(parts[1:3]) + ("/" if len(parts) == 2 else "")
        else:
            raise ValueError(f"Must be a ra.co link that names a place ({SITE}/events/de/berlin).")
    if "/" in value:
        country, _, area = value.strip("/").partition("/")
        country, area = country.strip().lower(), area.strip().lower()
        if not re.fullmatch(r"[a-z0-9]{2,3}", country) or (area and not _PLACE_PART_RE.match(area)):
            raise ValueError("Must be a place as <country code>/<area> (de/berlin), as in a ra.co events link.")
        if not area or area == "all":
            return {"country": country}
        return {"country": country, "area": area}
    if re.fullmatch(r"[A-Za-z]{2}", value):
        return {"country": site_country_code(value)}
    if len(value) < 2 or len(value) > 60:
        raise ValueError("Must be an area id (34), a place (de/berlin, berlin), a country (de, germany) "
                         "or a ra.co events link.")
    return {"name": value.lower()}


def place_key(text):
    """A place name as the site's url names write it: 'New York' ->
    'newyork', 'São Paulo' -> 'saopaulo' (letters and digits only, lower
    case, accents dropped)."""
    plain = unicodedata.normalize("NFKD", text or "")
    return re.sub(r"[^a-z0-9]", "", "".join(ch for ch in plain if not unicodedata.combining(ch)).lower())


def genre_key(text):
    """A genre as a caller may write it -> the form of the site's slugs:
    'Drum & Bass' -> 'drumbass', 'tech-house' -> 'techhouse'."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())
