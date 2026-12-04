"""The /resident-advisor/* endpoint functions (route_glue's route_table
calls them with the schema's loaded kwargs).

Every endpoint is one call to the site (queries.py), except:

  * an event list of an artist, a venue or a promoter first asks who that
    is (cached for a week): the list call answers no rows for an unknown
    id and for one with no events alike, and an artist's list wants the
    artist's id, which a slug has to be turned into
  * venues/list with include_closed asks twice (the site lists the open
    and the closed venues of an area apart)

A `location`, a `genre` and a `country` are looked up in the site's own
lists (locations/list, genres/list), which a pod keeps for six hours; one
that is not there is a 404.

Six endpoints are not cached here: the four profiles (venues, artists,
promoters, labels /details) and the two lists of an area (venues/list,
promoters/list). Their rows carry a website, so their routes take
website_contacts_crawl_mode, and contact_client.with_website_contacts
caches the site's answer itself.
"""
import math
import threading
from datetime import datetime, timezone

from cache import cached_call
from resident_advisor import cache_config as ttl
from resident_advisor import fetch, parsers, refs
from resident_advisor.fetch import ResidentAdvisorBadRequest, ResidentAdvisorNotFound
from scraper_utils import memo

PAGE_SIZE = 100             # the site's largest page (200 answers "Limit must not be greater than 100")
MAX_ROWS = 10000            # how deep the site pages a list: page 101 of 100 is empty and its total stops here

_MEMO = {}
_MEMO_LOCK = threading.Lock()


# ---- pagination ----------------------------------------------------------------------

def _pagination(page, total, rows_on_page):
    """The pagination block of a 100-row list. On a page past the end the
    site may give no total: the block then says only whether a next page
    can exist."""
    if total is None:
        return {"page": page, "items_per_page": PAGE_SIZE, "total_pages": None, "total_count": None,
                "has_next": rows_on_page >= PAGE_SIZE and page * PAGE_SIZE < MAX_ROWS}
    return {"page": page, "items_per_page": PAGE_SIZE, "total_pages": math.ceil(min(total, MAX_ROWS) / PAGE_SIZE),
            "total_count": total}


def _is_truncated(total):
    """The site's total stops at 10,000 and so do its pages: a list that
    large has rows no page reaches, and only narrower dates or filters
    bring them up."""
    return total is not None and total >= MAX_ROWS


# ---- the site's own lists: places and genres -----------------------------------------

def _locations():
    countries = parsers.parse_locations(fetch.fetch_locations())
    return {
        "countries_count": len(countries),
        "areas_count": sum(country["areas_count"] for country in countries),
        "countries": countries,
    }


def locations_list(**data):
    return cached_call("resident_advisor.locations_list", data, _locations, ttl.LOCATIONS_CACHE)


def _genres():
    genres = parsers.parse_genres(fetch.fetch_genres())
    return {"count": len(genres), "genres": genres}


def genres_list(**data):
    return cached_call("resident_advisor.genres_list", data, _genres, ttl.GENRES_CACHE)


def _country_brief(country):
    return {key: country[key] for key in ("id", "name", "code", "iso_code")}


def _build_place_index(countries):
    """The locations tree as lookup tables."""
    index = {"area_id": {}, "slug": {}, "code": {}, "iso": {}, "country_name": {}, "area_name": {}}
    for country in countries:
        code = (country.get("code") or "").lower()
        if code:
            index["code"][code] = country
        if country.get("iso_code"):
            index["iso"].setdefault(country["iso_code"].lower(), country)
        index["country_name"].setdefault(refs.place_key(country.get("name")), country)
        for area in country.get("areas") or []:
            index["area_id"][area["id"]] = (area, country)
            if area.get("slug"):
                index["slug"][area["slug"]] = (area, country)
                index["area_name"].setdefault(area["slug"].split("/", 1)[1], []).append((area, country))
            if not area.get("is_whole_country"):       # the one area of a small country is named "All"
                key = refs.place_key(area.get("name"))
                if key and (area, country) not in index["area_name"].get(key, []):
                    index["area_name"].setdefault(key, []).append((area, country))
    return index


def _place_index():
    return memo.expiring(_MEMO, _MEMO_LOCK, "places", ttl.MEMO_SECONDS,
                         lambda: _build_place_index(locations_list()["countries"]))


def _area_place(area, country):
    return {"type": "area", "name": area["name"], "slug": area["slug"], "link": area["link"], "area_id": area["id"],
            "timezone": area["timezone"], "country": _country_brief(country), "area_ids": [int(area["id"])]}


def _country_slug(country):
    """What a `location` param takes for a country: the code of the site's
    links. Where the bare code would be read as something else (ba and bh
    are the ISO codes of two other countries, 00 is a number), it is
    written <code>/all, which is always the site's own code."""
    code = (country["code"] or "").lower()
    if not code:
        return None
    try:
        return code if refs.resolve_location(code) == {"country": code} else f"{code}/all"
    except ValueError:
        return f"{code}/all"


def _country_place(country):
    return {"type": "country", "name": country["name"], "slug": _country_slug(country),
            "link": country["link"], "area_id": None, "timezone": None, "country": _country_brief(country),
            "area_ids": [int(area["id"]) for area in country["areas"]]}


def _find_country(index, code):
    """A country by the code of the site's links, the ISO two-letter code
    where the site writes another (gb -> uk) or the three-letter code."""
    code = (code or "").lower()
    return index["code"].get(code) or index["code"].get(refs.site_country_code(code)) or index["iso"].get(code)


def _place(location):
    """What a `location` param resolved to (refs.resolve_location) -> the
    place: its public description plus `area_ids`, the areas a search of it
    covers (an area covers its own sub-areas; a country is all its areas).
    A place the site does not have is a 404."""
    index = _place_index()
    if "area_id" in location:
        hit = index["area_id"].get(location["area_id"])
        if not hit:
            raise ResidentAdvisorNotFound(f"No area with id {location['area_id']} on ra.co "
                                          "(see /resident-advisor/locations/list).")
        return _area_place(*hit)
    if "country" in location:
        country = _find_country(index, location["country"])
        if not country:
            raise ResidentAdvisorNotFound(f"No country '{location['country']}' on ra.co "
                                          "(see /resident-advisor/locations/list).")
        if "area" not in location:
            return _country_place(country)
        hit = index["slug"].get(f"{country['code'].lower()}/{location['area']}")
        if not hit:
            raise ResidentAdvisorNotFound(f"No area '{location['area']}' in {country['name']} on ra.co "
                                          "(see /resident-advisor/locations/list).")
        return _area_place(*hit)
    key = refs.place_key(location["name"])
    country = index["country_name"].get(key) or (index["iso"].get(key) if len(key) == 3 else None)
    if country:
        return _country_place(country)
    hits = index["area_name"].get(key) or []
    if not hits and len(key) >= 4:
        # "new york" is the site's "New York City": the areas whose name starts with what was written.
        hits = [hit for name, named in index["area_name"].items() if name.startswith(key) for hit in named]
    if not hits:
        raise ResidentAdvisorNotFound(f"No place '{location['name']}' on ra.co "
                                      "(see /resident-advisor/locations/search).")
    # Two countries may each have a "Cambridge": the one with more venues is meant.
    return _area_place(*max(hits, key=lambda hit: hit[0].get("venues_count") or 0))


def _public_place(place):
    return {key: value for key, value in place.items() if key != "area_ids"} if place else None


def _area_only(location, what):
    """The area a list of venues or promoters is asked for: the site lists
    them by area, not by country. A country that is one area on the site
    (Iceland) is that area."""
    place = _place(location)
    if place["type"] == "area":
        return place
    if len(place["area_ids"]) == 1:
        return _area_place(*_place_index()["area_id"][str(place["area_ids"][0])])
    raise ResidentAdvisorBadRequest(
        f"location: {what} are listed by area, and {place['name']} is a country. Name one of its areas "
        f"(see /resident-advisor/locations/list), for example {_example_area(place)}.")


def _example_area(place):
    hits = [hit for hit in _place_index()["area_id"].values() if hit[1]["code"] == place["country"]["code"]]
    best = max(hits, key=lambda hit: hit[0].get("venues_count") or 0, default=None)
    return best[0]["slug"] if best else "de/berlin"


def _genre_slug(genre):
    """A genre's slug or name -> the slug of the site's list; one the site
    does not have is a 404."""
    slugs = memo.expiring(_MEMO, _MEMO_LOCK, "genres", ttl.MEMO_SECONDS, lambda: {
        key: row["slug"] for row in genres_list()["genres"] if row.get("slug")
        for key in (refs.genre_key(row["slug"]), refs.genre_key(row.get("name")))})
    slug = slugs.get(refs.genre_key(genre))
    if not slug:
        raise ResidentAdvisorNotFound(f"No genre '{genre}' on ra.co (see /resident-advisor/genres/list).")
    return slug


# ---- events/search -------------------------------------------------------------------

def _events_search(location, query, date_from, date_to, genre, event_type, picks_only, latitude, longitude,
                   radius_km, sort, page):
    place = _place(location) if location else None
    filters = {"listingDate": {"gte": date_from, **({"lte": date_to} if date_to else {})}}
    if place:
        ids = place["area_ids"]
        filters["areas"] = {"eq": ids[0]} if len(ids) == 1 else {"any": ids}
    genre_slug = _genre_slug(genre) if genre else None
    if genre_slug:
        filters["genre"] = {"any": [genre_slug]}
    if event_type:
        filters["eventType"] = {"eq": refs.EVENT_TYPES[event_type]}
    if picks_only:
        filters["isPick"] = {"eq": True}
    if query:
        filters["title"] = {"value": query}
    if latitude is not None:
        radius_km = radius_km or 10
        filters["location"] = {"latitude": latitude, "longitude": longitude, "distance": f"{radius_km:g}km"}
    referer = f"/events/{place['slug']}" if place and place["type"] == "area" else "/events"
    parsed = parsers.parse_event_listings(fetch.fetch_event_listings(filters, refs.EVENT_SORTS[sort], page, PAGE_SIZE,
                                                                     referer=referer))
    return {
        "location": _public_place(place),
        "date_from": date_from,
        "date_to": date_to,
        "genre": genre_slug,
        "event_type": event_type,
        "sort": sort,
        "facets": parsed["facets"],
        "is_truncated": _is_truncated(parsed["total_count"]),
        "pagination": _pagination(page, parsed["total_count"], len(parsed["events"])),
        "events": parsed["events"],
    }


def events_search(**data):
    return cached_call("resident_advisor.events_search", data, _events_search, ttl.SEARCH_CACHE)


# ---- events/details, events/bulk -----------------------------------------------------

def _events_details(event):
    return parsers.parse_event(fetch.fetch_event(event))


def events_details(**data):
    return cached_call("resident_advisor.events_details", data, _events_details, ttl.EVENT_CACHE)


def _events_bulk(events):
    rows = {row["id"]: row for row in parsers.parse_events(fetch.fetch_events_by_ids(events))}
    return {
        "requested_count": len(events),
        "found_count": sum(1 for event in events if event in rows),
        "not_found": [event for event in events if event not in rows],
        "events": [rows[event] for event in events if event in rows],
    }


def events_bulk(**data):
    return cached_call("resident_advisor.events_bulk", data, _events_bulk, ttl.EVENT_CACHE)


# ---- the events of a venue, an artist, a promoter ------------------------------------

def _now():
    """The moment "upcoming" and "past" part at, as the site's pages send it."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:00.000Z")


def _profile_events(kind, profile_id, period, year, sort, page, referer, country_code=None):
    """One page of the events the site lists for a profile. `kind` is the
    site's filter name: CLUB, ARTIST or PROMOTER."""
    period = period or ("all" if year else "upcoming")
    sort = sort or ("date_desc" if period == "past" else "date")
    filters = [{"type": kind, "value": str(profile_id)}]
    if period == "upcoming":
        filters.append({"type": "DATERANGE", "value": '{"gte":"%s"}' % _now()})
    elif period == "past":
        filters.append({"type": "DATERANGE", "value": '{"lt":"%s"}' % _now()})
    if year:
        filters.append({"type": "YEAR", "value": str(year)})
    if country_code:
        filters.append({"type": "COUNTRY", "value": country_code.lower()})
    sort_field, sort_order = refs.PROFILE_EVENT_SORTS[sort]
    aggregations = ["YEAR", "COUNTRY"] if kind == "ARTIST" else ["YEAR"]
    parsed = parsers.parse_profile_events(
        fetch.fetch_profile_events(filters, sort_field, sort_order, page, PAGE_SIZE, aggregations, referer))
    return period, sort, parsed


def _venue_name(venue):
    return parsers.parse_profile_name(fetch.fetch_venue_name(venue))


def _promoter_name(promoter):
    return parsers.parse_profile_name(fetch.fetch_promoter_name(promoter))


def _artist_name(slug=None, id=None):
    return parsers.parse_artist_name(fetch.fetch_artist_name(slug=slug, artist_id=id))


def _artist_head(artist):
    """Who an artist param names ({"slug"} or {"id"}): id, name, slug, link."""
    return cached_call("resident_advisor.artist_name", artist, _artist_name, ttl.PROFILE_NAME_CACHE)


def _venues_events(venue, period, year, sort, page):
    head = cached_call("resident_advisor.venue_name", {"venue": venue}, _venue_name, ttl.PROFILE_NAME_CACHE)
    period, sort, parsed = _profile_events("CLUB", venue, period, year, sort, page, f"/clubs/{venue}")
    return {
        "venue": head,
        "period": period,
        "year": year,
        "sort": sort,
        "years": parsed["years"],
        "is_truncated": _is_truncated(parsed["total_count"]),
        "pagination": _pagination(page, parsed["total_count"], len(parsed["events"])),
        "events": parsed["events"],
    }


def venues_events(**data):
    return cached_call("resident_advisor.venues_events", data, _venues_events, ttl.PROFILE_EVENTS_CACHE)


def _artists_events(artist, period, year, sort, page, country):
    head = _artist_head(artist)
    place = _country_of(country) if country else None
    period, sort, parsed = _profile_events("ARTIST", head["id"], period, year, sort, page, f"/dj/{head['slug'] or ''}",
                                           country_code=place["code"] if place else None)
    return {
        "artist": head,
        "period": period,
        "year": year,
        "country": place,
        "sort": sort,
        "years": parsed["years"],
        "countries": parsed["countries"],
        "is_truncated": _is_truncated(parsed["total_count"]),
        "pagination": _pagination(page, parsed["total_count"], len(parsed["events"])),
        "events": parsed["events"],
    }


def _country_of(country):
    """artists/events `country`: a code or a name -> the site's country
    (404 for one it does not have)."""
    index = _place_index()
    hit = _find_country(index, country) or index["country_name"].get(refs.place_key(country))
    if not hit:
        raise ResidentAdvisorNotFound(f"No country '{country}' on ra.co (see /resident-advisor/locations/list).")
    return _country_brief(hit)


def artists_events(**data):
    return cached_call("resident_advisor.artists_events", data, _artists_events, ttl.PROFILE_EVENTS_CACHE)


def _promoters_events(promoter, period, year, sort, page):
    head = cached_call("resident_advisor.promoter_name", {"promoter": promoter}, _promoter_name, ttl.PROFILE_NAME_CACHE)
    period, sort, parsed = _profile_events("PROMOTER", promoter, period, year, sort, page, f"/promoters/{promoter}")
    return {
        "promoter": head,
        "period": period,
        "year": year,
        "sort": sort,
        "years": parsed["years"],
        "is_truncated": _is_truncated(parsed["total_count"]),
        "pagination": _pagination(page, parsed["total_count"], len(parsed["events"])),
        "events": parsed["events"],
    }


def promoters_events(**data):
    return cached_call("resident_advisor.promoters_events", data, _promoters_events, ttl.PROFILE_EVENTS_CACHE)


# ---- profiles (cached by contact_client.with_website_contacts at the route) ----------

def venues_details(venue):
    return parsers.parse_venue(fetch.fetch_venue(venue))


def artists_details(artist):
    return parsers.parse_artist(fetch.fetch_artist(slug=artist.get("slug"), artist_id=artist.get("id")))


def promoters_details(promoter):
    return parsers.parse_promoter(fetch.fetch_promoter(promoter))


def labels_details(label):
    return parsers.parse_label(fetch.fetch_label(label))


# ---- venues/list, promoters/list (cached by with_website_contacts at the route) -------

def venues_list(location, sort, include_closed):
    place = _area_only(location, "venues")
    area_id = place["area_id"]
    if sort == "popular":
        rows = fetch.fetch_venues(area_id, refs.LIST_SORTS[sort], closed=False, limit=refs.POPULAR_LIMIT)
    else:
        rows = fetch.fetch_venues(area_id, refs.LIST_SORTS[sort], closed=False)
        if include_closed:
            rows = sorted(rows + fetch.fetch_venues(area_id, refs.LIST_SORTS[sort], closed=True),
                          key=lambda row: (row.get("name") or "").strip().lower())
    venues = parsers.parse_venues(rows)
    return {
        "location": _public_place(place),
        "sort": sort,
        "count": len(venues),
        "venues": venues,
    }


def promoters_list(location, sort):
    place = _area_only(location, "promoters")
    limit = refs.POPULAR_LIMIT if sort == "popular" else None
    promoters = parsers.parse_promoters(fetch.fetch_promoters(place["area_id"], refs.LIST_SORTS[sort], limit=limit))
    return {
        "location": _public_place(place),
        "sort": sort,
        "count": len(promoters),
        "promoters": promoters,
    }


# ---- search/all, locations/search ----------------------------------------------------

def _search_all(query, types):
    """`types` in the answer is the caller's own filter: null = every type."""
    indices = [refs.SEARCH_TYPES[kind] for kind in types or refs.SEARCH_TYPES]
    results = parsers.parse_search(fetch.fetch_search(query, indices, refs.SEARCH_LIMIT))
    return {"query": query, "types": types, "count": len(results), "results": results}


def search_all(**data):
    return cached_call("resident_advisor.search_all", data, _search_all, ttl.SITE_SEARCH_CACHE)


def _location_row(place_type, area, country):
    """A row of locations/search: an area with what the tree says of it,
    or a country (a search of it covers all its areas)."""
    if place_type == "country":
        return {"type": "country", "name": country["name"], "slug": _country_slug(country),
                "link": country["link"], "area_id": None, "timezone": None, "population": None, "coordinates": None,
                "events_count": None, "venues_count": None, "country": _country_brief(country)}
    return {"type": "area", "name": area["name"], "slug": area["slug"], "link": area["link"], "area_id": area["id"],
            "timezone": area["timezone"], "population": area["population"], "coordinates": area["coordinates"],
            "events_count": area["events_count"], "venues_count": area["venues_count"],
            "country": _country_brief(country)}


def _locations_search(query):
    """The site's own place search, each hit completed from the locations
    tree (time zone, counts, coordinates), then the countries and areas of
    the tree whose name starts with the query: the site's search knows
    areas only, so "germ" alone would find nothing. `slug` is what a
    `location` param takes."""
    index = _place_index()
    key = refs.place_key(query)
    locations, seen = [], set()

    def add(place_type, area, country):
        mark = (place_type, country["id"] if place_type == "country" else area["id"])
        if mark not in seen:
            seen.add(mark)
            locations.append(_location_row(place_type, area, country))

    for hit in parsers.parse_search(fetch.fetch_search(query, [refs.SEARCH_TYPES["location"]], refs.SEARCH_LIMIT)):
        known = index["area_id"].get(hit["id"]) if hit["type"] == "location" else None
        if known:
            add("area", *known)
    if key:
        for name, country in index["country_name"].items():
            if name.startswith(key):
                add("country", None, country)
        for name, hits in index["area_name"].items():
            if name.startswith(key):
                for area, country in sorted(hits, key=lambda hit: -(hit[0].get("venues_count") or 0)):
                    add("area", area, country)
    return {"query": query, "count": len(locations), "locations": locations}


def locations_search(**data):
    return cached_call("resident_advisor.locations_search", data, _locations_search, ttl.SITE_SEARCH_CACHE)
