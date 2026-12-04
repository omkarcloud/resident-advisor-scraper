"""Pure parsers: a raw ra.co GraphQL record -> the clean public shape. No
network, no caching.

Fixtures (resident_advisor/fixtures/, answers of queries.py's documents,
captured 2026-12-04 from the site's own endpoint):

  event_new_ticketing.json     an event of several days on the site's newer
                               ticket list (tiers at the top level)
  event_legacy_tickets.json    an event on the older ticket list, with a
                               booking link and a player link
  event_ticket_steps.json      a festival whose tickets come in steps and
                               groups (accommodation, transport, passes)
  event_ticket_groups.json     a festival whose tickets come in groups
  event_festival.json          a festival with a long lineup
  event_pick.json              an RA Pick, two images
  event_child_events.json      an event made of other events
  event_secret_venue.json      a venue that is not announced yet (TBA)
  event_not_yet_on_sale.json   tickets that go on sale later
  event_no_tickets.json        an event with no ticket of either list
  event_past_2019.json         a past event
  event_old_2003.json          an event of 2003: no times, no image
  event_not_found.json         {"data": {"event": null}}
  events_by_ids.json           two records for three ids asked (one unknown)
  event_listings_berlin.json.gz  a page of the events search (100 rows)
  event_listings_past_end.json a page past the last one
  event_listings_none.json     a search that matches nothing
  venue_events_upcoming.json.gz  a venue's upcoming events (19)
  artist_events_past_us.json.gz  an artist's past events in one country,
                               with the year and country lists
  profile_events_past_end.json a page past the last one ("data": null)
  venue.json, venue_sparse.json, venue_closed.json, venue_not_found.json
  venues_berlin_popular.json, venues_berlin_closed.json.gz
  artist.json, artist_sparse.json, artist_not_found.json
  promoter.json, promoter_tresor.json, promoter_not_found.json
  promoters_berlin_popular.json
  label.json (272 artists, 64 reviews), label_not_found.json
  search_berghain.json, search_areas.json, search_nothing.json
  locations.json.gz (202 countries, 645 areas), genres.json

Conventions:
  * a missing value is null and its key is always there; the site's "" and
    its "0" for "not set" (capacity, a promoter's venue) are null
  * `link` is always a full https://ra.co/... link
  * an event's `date`, `start_time` and `end_time` are the venue's own
    clock, as the page shows them; `start_time_utc` / `end_time_utc` are
    the same instants in UTC and `timezone` the zone they were read in
  * every other time (posted, updated, ticket sale windows) is UTC
  * a price is a number in whole units of its `currency`; an event's `cost`
    is the promoter's own text for the door price ("10/15", "Free") and
    names no currency
  * two ids of the answers are the site's bookkeeping and are not returned:
    the id of a search listing row (the event's own id is) and the id of a
    promoter's social link row
"""
import re

from resident_advisor import refs
from scraper_utils import dates, text
from scraper_utils.values import as_dict, as_list, g, to_int, year

_ARTIST_TAG_RE = re.compile(r"</?artist\b[^>]*>", re.I)
_LOCAL_TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})")

# The older ticket list's states -> the public word.
_LEGACY_TICKET_STATUS = {"VALID": "available", "SOLDOUT": "sold_out", "NOTYETONSALE": "not_yet_on_sale",
                         "NOTYETONSALECOMBO": "not_yet_on_sale", "NOLONGERONSALE": "no_longer_on_sale"}
# The newer ticket list's display states.
_TIER_STATUS = {"available": "available", "pending": "not_yet_on_sale", "soldOut": "sold_out"}


# ---- small values --------------------------------------------------------------------

def _str(value):
    """A trimmed string; None for '' and for what is no string."""
    return text.stripped(value)


def _id(value):
    """An id as a string; None for none and for the site's 0 ("not set")."""
    if value is None or isinstance(value, bool):
        return None
    value = str(value).strip()
    return value if value and value != "0" else None


def _count(value):
    return to_int(value)


def _snake(value):
    """'CurrentlyOnSale' / 'FLYERFRONT' -> 'currently_on_sale' / 'flyerfront'."""
    value = _str(value)
    if not value:
        return None
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", value).lower()


def _local_time(value):
    """'2026-12-04T23:00:00.000' -> '2026-12-04T23:00:00' (the venue's clock)."""
    match = _LOCAL_TIME_RE.match(value) if isinstance(value, str) else None
    return f"{match.group(1)}T{match.group(2)}" if match else None


def _utc(value):
    """'2026-11-17T11:00:00.000Z' -> '2026-11-17T11:00:00Z'."""
    return dates.iso_utc(value)


def _coordinates(raw):
    """{latitude, longitude} -> the same as numbers; None when the site has
    none (null, or 0 / 0 for a venue that is not announced)."""
    latitude, longitude = g(raw, "latitude"), g(raw, "longitude")
    if not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
        return None
    if isinstance(latitude, bool) or (latitude == 0 and longitude == 0):
        return None
    return {"latitude": latitude, "longitude": longitude}


def _capacity(value):
    """'1500' -> 1500; the site's '0' and '' (not set) -> None."""
    number = to_int(value)
    return number if number and number > 0 else None


# What only fills a form's box: no letter and no digit of any script ("-", "?"), or n/a, none,
# null. A text written in Cyrillic or Japanese is a text.
_FILLER_RE = re.compile(r"^(?:[\W_]*|n\s*/?\s*a|none|null)$", re.I)


def _filled(value):
    """A text a promoter or a venue typed into the site's form, or None for
    what only fills the box ("-", "?", "N/A")."""
    value = text.clean(value)
    return None if not value or _FILLER_RE.match(value) else value


def _cost(value):
    """What the promoter wrote for the price at the door, as text ("10/15",
    "Free", "25€ + BF"; it names no currency of its own). What only fills
    the box ("-", "?", "n/a") is null."""
    return _filled(value)


def _set_times(raw):
    """An event's set times: {status: set | public | passed, lineup}. Null
    for the site's NONE (no set times were entered)."""
    raw = as_dict(raw)
    status = _str(raw.get("status"))
    lineup = _lineup(raw.get("lineup"))
    if not lineup and (not status or status == "NONE"):
        return None
    return {"status": None if status == "NONE" else _snake(status), "lineup": lineup}


def _social_link(value):
    """A profile link as the site stores it, with its doubled slash mended
    ('https://www.discogs.com/artist//77025-Ben-Klock')."""
    value = _str(value)
    if not value:
        return None
    return re.sub(r"(?<!:)/{2,}", "/", value)


def _lineup(value):
    """The lineup as text: the site's <artist id="966">Ben Klock</artist>
    marks are dropped, the line breaks kept. A lineup of "N/A" or "-" is
    null."""
    if not isinstance(value, str):
        return None
    lineup = text.multiline(_ARTIST_TAG_RE.sub("", value))
    return None if not lineup or _FILLER_RE.match(lineup) else lineup


# ---- places --------------------------------------------------------------------------

def parse_country(raw):
    """A country as the site names it. `code` is the code of the site's own
    links (UK for the United Kingdom, TK for Turkey), `iso_code` the
    three-letter one."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "code": (_str(raw.get("urlCode")) or "").upper() or None,
        "iso_code": _str(raw.get("isoCode")),
    }


def _area_slug(raw, country_code):
    """'de/berlin': what a `location` param takes, and the tail of the
    area's ra.co links."""
    url_name = _str(g(raw, "urlName"))
    return f"{country_code.lower()}/{url_name.lower()}" if url_name and country_code else None


def parse_area(raw):
    """An area (a city or a region) inside a record."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    country = parse_country(raw.get("country"))
    code = (country or {}).get("code")
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "slug": _area_slug(raw, code),
        "link": refs.events_link(code, _str(raw.get("urlName"))),
        "parent_id": _id(raw.get("parentId")),
        "is_whole_country": bool(raw.get("isCountry")),
        "timezone": _str(raw.get("ianaTimeZone")),
        "country": country,
    }


# ---- people and profiles inside a record ---------------------------------------------

def _artist_row(raw):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    row = {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "slug": _str(raw.get("urlSafeName")),
        "link": refs.site_link(raw.get("contentUrl")),
        "image": _str(raw.get("image")),
        "follower_count": _count(raw.get("followerCount")),
    }
    if "country" in raw:
        row["country"] = parse_country(raw.get("country"))
    return row


def _rows(values, parse):
    return [row for row in (parse(value) for value in as_list(values)) if row]


def _venue_in_event(raw):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "address": _str(raw.get("address")),
        "is_tba": bool(raw.get("tba")),
        "is_closed": bool(raw.get("isClosed")),
        "capacity": _capacity(raw.get("capacity")),
        "coordinates": _coordinates(raw.get("location")),
    }


def _promoter_in_event(raw):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "is_festival": bool(raw.get("isFestival")),
        "logo": _str(raw.get("logoUrl")),
        "follower_count": _count(raw.get("followerCount")),
    }


def _genre(raw):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "slug": _str(raw.get("slug")),
        "link": refs.site_link(raw.get("contentUrl")),
    }


# ---- an event's tickets --------------------------------------------------------------

def _legacy_ticket(raw):
    """A row of the older ticket list."""
    status = _str(raw.get("validType"))
    return {
        "id": _id(raw.get("id")),
        "title": _str(raw.get("title")),
        "description": None,
        "group": None,
        "step": None,
        "status": _LEGACY_TICKET_STATUS.get(status, _snake(status)),
        "sale_status": None,
        "is_sold_out": status == "SOLDOUT",
        "is_add_on": bool(raw.get("isAddOn")),
        "price": raw.get("priceRetail") if isinstance(raw.get("priceRetail"), (int, float)) else None,
        "fee": raw.get("bookingFee") if isinstance(raw.get("bookingFee"), (int, float)) else None,
        "promo_price": None,
        "promo_fee": None,
        "price_type": "free" if raw.get("priceRetail") == 0 else "price",
        "currency": _str(g(raw, "currency", "code")),
        "min_per_order": None,
        "max_per_order": None,
        "on_sale_from": _utc(raw.get("onSaleFrom")),
        "on_sale_until": _utc(raw.get("onSaleUntil")),
        "created_at": _utc(raw.get("dateCreated")),
        "updated_at": None,
    }


def _tier(raw, group=None, step=None):
    """A tier of the newer ticket list; `group` and `step` are the group
    and the step of the basket it is listed under, when it has them."""
    cost = as_dict(raw.get("ticketCost"))
    quantity = as_dict(raw.get("availableOrderQuantity"))
    period = as_dict(raw.get("ticketSalesPeriod"))
    status = _str(raw.get("displayStatus"))
    return {
        "id": _id(raw.get("id")),
        "title": _str(raw.get("title")),
        "description": text.multiline(raw.get("description")),
        "group": group,
        "step": step,
        "status": _TIER_STATUS.get(status, _snake(status)),
        "sale_status": _snake(g(raw, "saleStatus", "name")),
        "is_sold_out": bool(g(raw, "saleStatus", "soldOut")) or status == "soldOut",
        "is_add_on": False,
        "price": cost.get("displayPrice") if isinstance(cost.get("displayPrice"), (int, float)) else None,
        "fee": cost.get("displayFee") if isinstance(cost.get("displayFee"), (int, float)) else None,
        "promo_price": cost.get("displayPromoPrice") if isinstance(cost.get("displayPromoPrice"), (int, float)) else None,
        "promo_fee": cost.get("displayPromoFee") if isinstance(cost.get("displayPromoFee"), (int, float)) else None,
        "price_type": _str(cost.get("type")),
        "currency": _str(g(raw, "currency", "code")),
        "min_per_order": _count(quantity.get("minPerTier")) or None,
        "max_per_order": _count(quantity.get("maxPerTier")) or None,
        "on_sale_from": _utc(period.get("startDate")),
        "on_sale_until": _utc(period.get("endDate")),
        "created_at": _utc(raw.get("createdAt")),
        "updated_at": _utc(raw.get("updatedAt")),
    }


def _group(raw, step=None):
    """A ticket group -> (its public row, its tiers)."""
    name = _str(raw.get("name"))
    row = {
        "id": _id(raw.get("id")),
        "name": name,
        "description": text.multiline(raw.get("description")),
        "step": step,
        "category": _str(g(raw, "ticketCategory", "name")),
        "sub_category": _str(g(raw, "ticketSubCategory", "name")),
        "image": _str(g(raw, "image", "imageUrl")),
    }
    tiers = [_tier(tier, group=name, step=step) for tier in as_list(raw.get("ticketTiers"))
             if isinstance(tier, dict) and not g(tier, "saleStatus", "hidden")]
    return row, tiers


def parse_tickets(event):
    """The ticket block of an event: one row a ticket, whichever of the
    site's two ticket lists the event is on.

    The older list (`system` "legacy") is flat. The newer one (`system`
    "entire") may sort its tiers into groups ("Weekend pass") and its groups
    into the steps of the basket ("Accommodation", "Transportation"): each
    ticket names its `group` and `step`, and `groups` / `steps` carry their
    descriptions. A tier the site marks hidden is left out, as on the page.
    """
    system = _snake(event.get("ticketingSystem"))
    ticketing = as_dict(event.get("ticketing"))
    tickets = [_legacy_ticket(row) for row in as_list(event.get("tickets")) if isinstance(row, dict)]
    groups, steps = [], []
    for item in as_list(ticketing.get("ticketListingItems")):
        if not isinstance(item, dict):
            continue
        kind = item.get("__typename")
        if kind == "Ticketing_TicketStep":
            step = _str(item.get("name"))
            steps.append({"id": _id(item.get("id")), "name": step,
                          "description": text.multiline(item.get("description"))})
            for raw_group in as_list(item.get("ticketGroups")):
                if isinstance(raw_group, dict):
                    row, tiers = _group(raw_group, step=step)
                    groups.append(row)
                    tickets.extend(tiers)
        elif kind == "Ticketing_TicketGroup":
            row, tiers = _group(item)
            groups.append(row)
            tickets.extend(tiers)
        elif not g(item, "saleStatus", "hidden"):
            tickets.append(_tier(item))
    currency = next((ticket["currency"] for ticket in tickets if ticket["currency"]), None)
    if not currency and tickets:
        currency = _str(g(ticketing, "currency", "code"))
    is_available = any(ticket["status"] == "available" for ticket in tickets)
    if system == "entire" and isinstance(ticketing.get("isAnyTicketTierAvailable"), bool):
        is_available = ticketing["isAnyTicketTierAvailable"]       # the site's own answer for the newer list
    return {
        "system": system,
        "currency": currency,
        "is_available": is_available,
        "is_resale_active": bool(event.get("resaleActive")),
        "presale_status": _snake(event.get("presaleStatus")),
        "count": len(tickets),
        "tickets": tickets,
        "groups": groups,
        "steps": steps,
    }


# ---- events --------------------------------------------------------------------------

def _image(raw):
    if not isinstance(raw, dict) or not _str(raw.get("filename")):
        return None
    kind = _str(raw.get("type"))
    return {
        "id": _id(raw.get("id")),
        "link": refs.site_link(raw.get("filename")),
        "type": {"FLYERFRONT": "flyer_front", "FLYERBACK": "flyer_back"}.get(kind, _snake(kind)),
        "alt": _str(raw.get("alt")),
    }


def _pick(raw):
    """An RA Pick: the editors' recommendation and who wrote it."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    author = as_dict(raw.get("author"))
    return {
        "id": _id(raw.get("id")),
        "text": text.html_to_text(raw.get("blurb")),
        "author": {
            "id": _id(author.get("id")),
            "name": _str(author.get("name")),
            "username": _str(author.get("username")),
            "is_contributor": bool(author.get("contributor")),
        } if author.get("id") else None,
    }


def _promotional_link(raw):
    if not isinstance(raw, dict) or not _str(raw.get("url")):
        return None
    return {"title": _str(raw.get("title")), "link": _str(raw.get("url"))}


def _player_link(raw):
    """A track or a mix the promoter attached. The site stores the link
    itself, or the id of the track on the named service."""
    source = _str(g(raw, "sourceId"))
    if not source:
        return None
    is_link = source.startswith(("http://", "https://"))
    return {
        "id": _id(raw.get("id")),
        "service": _str(g(raw, "audioService", "name")),
        "link": source if is_link else None,
        "source_id": None if is_link else source,
    }


def _child_event(raw, zone):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    start, end = _times(raw, zone)
    return {
        "id": _id(raw.get("id")),
        "title": _str(raw.get("title")),
        "link": refs.site_link(raw.get("contentUrl")) or refs.event_link(_id(raw.get("id"))),
        "date": dates.iso_day(raw.get("date")),
        "start_time": start["local"],
        "end_time": end["local"],
        "start_time_utc": start["utc"],
        "end_time_utc": end["utc"],
        "is_ticketed": bool(raw.get("isTicketed")),
    }


def _times(raw, zone):
    """An event's start and end -> ({"local", "utc"}, {"local", "utc"}).
    Records of the site's early years carry the day's midnight as both:
    no time is known then, and both are None."""
    start, end = _local_time(raw.get("startTime")), _local_time(raw.get("endTime"))
    if start and start == end:
        start = end = None
    return ({"local": start, "utc": dates.wall_clock_utc(start, zone) if start and zone else None},
            {"local": end, "utc": dates.wall_clock_utc(end, zone) if end and zone else None})


def parse_event(raw):
    """One event's full record (events/details, events/bulk and every row
    of an event list). None for what is no event."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    event_id = _id(raw.get("id"))
    zone = _str(g(raw, "area", "ianaTimeZone"))
    start, end = _times(raw, zone)
    images = _rows(raw.get("images"), _image)
    tickets = parse_tickets(raw)
    return {
        "id": event_id,
        "title": _str(raw.get("title")),
        "link": refs.site_link(raw.get("contentUrl")) or refs.event_link(event_id),
        "date": dates.iso_day(raw.get("date")),
        "start_time": start["local"],
        "end_time": end["local"],
        "start_time_utc": start["utc"],
        "end_time_utc": end["utc"],
        "timezone": zone,
        "time_text": text.clean(raw.get("time")),
        "is_festival": bool(raw.get("isFestival")),
        "is_multi_day": bool(raw.get("isMultiDayEvent")),
        "is_pick": isinstance(raw.get("pick"), dict),
        "is_ticketed": bool(raw.get("isTicketed")) or bool(tickets["tickets"]),
        "cost": _cost(raw.get("cost")),
        "minimum_age": _count(raw.get("minimumAge")) or None,
        "description": text.multiline(raw.get("content")),
        "lineup": _lineup(raw.get("lineup")),
        "artists": _rows(raw.get("artists"), _artist_row),
        "genres": _rows(raw.get("genres"), _genre),
        "venue": _venue_in_event(raw.get("venue")),
        "has_secret_venue": bool(raw.get("hasSecretVenue")),
        "secret_venue_reveal": {
            "reveal_time": _local_time(g(raw, "secretVenueReveal", "revealDate")),
            "message": text.multiline(g(raw, "secretVenueReveal", "message")),
        } if isinstance(raw.get("secretVenueReveal"), dict) else None,
        "area": parse_area(raw.get("area")),
        "promoters": _rows(raw.get("promoters"), _promoter_in_event),
        "interested_count": _count(raw.get("interestedCount")),
        "image": (images[0]["link"] if images else None) or _str(raw.get("flyerFront")),
        "images": images,
        "flyer_front": _str(raw.get("flyerFront")),
        "flyer_back": _str(raw.get("flyerBack")),
        "pick": _pick(raw.get("pick")),
        "promotional_links": _rows(raw.get("promotionalLinks"), _promotional_link),
        "player_links": _rows(raw.get("playerLinks"), _player_link),
        "set_times": _set_times(raw.get("setTimes")),
        "child_events": [row for row in (_child_event(child, zone) for child in as_list(raw.get("childEvents"))) if row],
        "ticketing": tickets,
        "admin": {"id": _id(g(raw, "admin", "id")), "username": _str(g(raw, "admin", "username"))}
        if g(raw, "admin", "id") else None,
        "posted_at": _utc(raw.get("datePosted")),
        "created_at": _utc(raw.get("dateCreated")),
        "updated_at": _utc(raw.get("dateUpdated")),
    }


def parse_events(rows):
    """A list of raw events -> their records (what is no event is dropped)."""
    return _rows(rows, parse_event)


def parse_event_listings(raw):
    """A page of the events search -> {"events", "total_count", "facets"}.

    A row is one day of an event: an event of three days is listed on each
    of them, and `listing_date` says which day the row stands for. The
    site's total stops at 10,000 and is -1 on a page past the end: -1 is
    read as "not given" (None)."""
    raw = as_dict(raw)
    events = []
    for row in as_list(raw.get("data")):
        event = parse_event(g(row, "event"))
        if event:
            events.append({"listing_date": dates.iso_day(g(row, "listingDate")), **event})
    total = raw.get("totalResults")
    options = as_dict(raw.get("filterOptions"))
    return {
        "events": events,
        "total_count": total if isinstance(total, int) and total >= 0 else None,
        "facets": {
            "genres": [{"name": _str(option.get("label")), "slug": _str(option.get("value")),
                        "count": _count(option.get("count"))}
                       for option in as_list(options.get("genre")) if isinstance(option, dict)],
            "event_types": [{"type": refs.EVENT_TYPE_OF.get(to_int(option.get("value")), _str(str(option.get("value")))),
                             "count": _count(option.get("count"))}
                            for option in as_list(options.get("eventType")) if isinstance(option, dict)],
        },
    }


def parse_profile_events(raw):
    """A page of a venue's, an artist's or a promoter's events ->
    {"events", "total_count", "years", "countries"}. `years` are the years
    the list has events in; `countries` (an artist's list only) the
    countries, each with the code the `country` param takes. A page past
    the end has no rows and a total of -1 (None here)."""
    raw = as_dict(raw)
    total = raw.get("totalResults")
    years, countries = [], []
    for aggregation in as_list(raw.get("aggregations")):
        kind = g(aggregation, "type")
        for value in as_list(g(aggregation, "values")):
            if kind == "YEAR" and to_int(g(value, "value")):
                years.append(to_int(g(value, "value")))
            elif kind == "COUNTRY" and _str(g(value, "value")):
                countries.append({"code": _str(g(value, "value")).upper(), "name": _str(g(value, "name"))})
    return {
        "events": parse_events(raw.get("data")),
        "total_count": total if isinstance(total, int) and total >= 0 else None,
        "years": sorted(set(years), reverse=True),
        "countries": countries,
    }


# ---- venues --------------------------------------------------------------------------

def parse_venue(raw):
    """A venue's page."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    top_artists = _rows(raw.get("topArtists"), _artist_row)
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "is_closed": bool(raw.get("isClosed")),
        "is_tba": bool(raw.get("tba")),
        "address": _str(raw.get("address")),
        "coordinates": _coordinates(raw.get("location")),
        "area": parse_area(raw.get("area")),
        "website": _str(raw.get("website")),
        "phone": _filled(raw.get("phone")),
        "capacity": _capacity(raw.get("capacity")),
        "description": text.html_to_text(raw.get("blurb")),
        "is_described_by_ra": bool(raw.get("raSays")),
        "logo": _str(raw.get("logoUrl")),
        "photo": _str(raw.get("photo")),
        "follower_count": _count(raw.get("followerCount")),
        "events_this_year_count": _count(raw.get("eventCountThisYear")),
        "top_artists": top_artists,
    }


def parse_venue_row(raw):
    """A row of venues/list."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "is_closed": bool(raw.get("isClosed")),
        "address": _str(raw.get("address")),
        "coordinates": _coordinates(raw.get("location")),
        "website": _str(raw.get("website")),
        "phone": _filled(raw.get("phone")),
        "capacity": _capacity(raw.get("capacity")),
        "logo": _str(raw.get("logoUrl")),
        "follower_count": _count(raw.get("followerCount")),
        "events_this_year_count": _count(raw.get("eventCountThisYear")),
    }


def parse_venues(rows):
    return _rows(rows, parse_venue_row)


# ---- artists -------------------------------------------------------------------------

def _label_row(raw):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "image": _str(raw.get("imageUrl")),
        "follower_count": _count(raw.get("followerCount")),
    }


def _venue_ref(raw):
    """A venue named inside another record. A venue that is not announced
    has an id and the name "TBA" but no page."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    row = {"id": _id(raw.get("id")), "name": _str(raw.get("name")), "link": refs.site_link(raw.get("contentUrl"))}
    if "area" in raw:
        row["area"] = _area_ref(raw.get("area"))
    return row


def _area_ref(raw):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    country = parse_country(raw.get("country"))
    code = (country or {}).get("code")
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "slug": _area_slug(raw, code),
        "link": refs.events_link(code, _str(raw.get("urlName"))),
        "country": country,
    }


def parse_artist(raw):
    """An artist's page: the profile, the booking contact behind the page's
    "Show booking info", the biography and the page's statistics."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    biography = as_dict(raw.get("biography"))
    first_event = as_dict(raw.get("firstEvent"))
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "slug": _str(raw.get("urlSafeName")),
        "link": refs.site_link(raw.get("contentUrl")),
        "status": _snake((_str(raw.get("status")) or "").replace("TOP1000", "top_1000")) or None,
        "first_name": _str(raw.get("firstName")),
        "last_name": _str(raw.get("lastName")),
        "aliases": text.clean(raw.get("aliases")),
        "pronouns": _str(raw.get("pronouns")),
        "image": _str(raw.get("image")),
        "cover_image": _str(raw.get("coverImage")),
        "area": parse_area(raw.get("area")),
        "country": parse_country(raw.get("country")),
        "resident_country": parse_country(raw.get("residentCountry")),
        "website": _str(raw.get("website")),
        "booking_details": text.html_to_text(raw.get("bookingDetails")),
        "social": {
            "facebook": _social_link(raw.get("facebook")),
            "instagram": _social_link(raw.get("instagram")),
            "twitter": _social_link(raw.get("twitter")),
            "soundcloud": _social_link(raw.get("soundcloud")),
            "bandcamp": _social_link(raw.get("bandcamp")),
            "discogs": _social_link(raw.get("discogs")),
        },
        "follower_count": _count(raw.get("followerCount")),
        "upcoming_events_count": _count(raw.get("upcomingEventsCount")),
        "biography": {
            "summary": text.html_to_text(biography.get("blurb")),
            "text": text.html_to_text(biography.get("content")),
        } if biography else None,
        "first_event": {
            "id": _id(first_event.get("id")),
            "title": _str(first_event.get("title")),
            "link": refs.site_link(first_event.get("contentUrl")),
            "date": dates.iso_day(first_event.get("date")),
            "venue": _venue_ref(first_event.get("venue")),
            "area": _area_ref(first_event.get("area")),
        } if first_event.get("id") else None,
        "venues_most_played": _rows(raw.get("venuesMostPlayed"), _venue_ref),
        "regions_most_played": _rows(raw.get("regionsMostPlayed"), _area_ref),
        "related_artists": _rows(raw.get("relatedArtists"), _artist_row),
        "labels": _rows(raw.get("labels"), _label_row),
    }


def parse_artist_name(raw):
    """Who an artist is: the head of artists/events."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {"id": _id(raw.get("id")), "name": _str(raw.get("name")), "slug": _str(raw.get("urlSafeName")),
            "link": refs.site_link(raw.get("contentUrl"))}


def parse_profile_name(raw):
    """Who a venue or a promoter is: the head of their event list."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {"id": _id(raw.get("id")), "name": _str(raw.get("name")), "link": refs.site_link(raw.get("contentUrl"))}


# ---- promoters -----------------------------------------------------------------------

_PROMOTER_PLATFORMS = ("facebook", "instagram", "twitter", "youtube", "soundcloud", "telegram", "discord")


def _promoter_social(raw):
    """One link a platform: the promoter's own fields first, then the
    page's list of social links (the same platforms, newer profiles)."""
    social = {platform: _social_link(raw.get(platform)) for platform in _PROMOTER_PLATFORMS}
    for row in as_list(raw.get("socialMediaLinks")):
        platform = (_str(g(row, "platform")) or "").lower()
        if platform in social and not social[platform]:
            social[platform] = _social_link(g(row, "link"))
    return social


def parse_promoter(raw):
    """A promoter's page. `email` is in the site's record but answers null
    to a visitor."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "is_festival": bool(raw.get("isFestival")),
        "has_ticket_access": bool(raw.get("hasTicketAccess")),
        "venue_id": _id(raw.get("venueId")),
        "area": parse_area(raw.get("area")),
        "description": text.html_to_text(raw.get("blurb")),
        "website": _str(raw.get("website")),
        "email": _str(raw.get("email")),
        "social": _promoter_social(raw),
        "logo": _str(raw.get("logoUrl")),
        "cover_image": _str(raw.get("coverUrl")),
        "follower_count": _count(raw.get("followerCount")),
        "upcoming_events_count": _count(raw.get("upcomingEventsCount")),
    }


def parse_promoter_row(raw):
    """A row of promoters/list."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "is_festival": bool(raw.get("isFestival")),
        "website": _str(raw.get("website")),
        "logo": _str(raw.get("logoUrl")),
        "follower_count": _count(raw.get("followerCount")),
        "upcoming_events_count": _count(raw.get("upcomingEventsCount")),
    }


def parse_promoters(rows):
    return _rows(rows, parse_promoter_row)


# ---- labels --------------------------------------------------------------------------

def _review(raw):
    """A release of the label the site reviewed."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    return {
        "id": _id(raw.get("id")),
        "title": _str(raw.get("title")),
        "link": refs.site_link(raw.get("contentUrl")),
        "type": _snake(raw.get("type")),
        "is_recommended": bool(raw.get("recommended")),
        "summary": text.html_to_text(raw.get("blurb")),
        "image": _str(raw.get("imageUrl")),
        "release_date": _str(raw.get("releaseDate")),
        "catalogue": _filled(raw.get("catalogue")),
        "label": _str(raw.get("label")),
        "published_at": _utc(raw.get("date")),
    }


def parse_label(raw):
    """A record label's page: the profile, its artists and the site's
    reviews of its releases."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    artists = _rows(raw.get("artists"), _artist_row)
    reviews = _rows(raw.get("reviews"), _review)
    established = _str(raw.get("dateEstablished"))
    if established and not established.strip("0"):      # the site's "0" for a year nobody entered (Mad Decent)
        established = None
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "link": refs.site_link(raw.get("contentUrl")),
        "area": parse_area(raw.get("area")),
        "established": established,
        "established_year": year(established) if established and re.fullmatch(r"\d{4}", established) else None,
        "description": text.html_to_text(raw.get("blurb")),
        "website": _str(raw.get("link")),
        "social": {
            "facebook": _social_link(raw.get("facebook")),
            "twitter": _social_link(raw.get("twitter")),
            "soundcloud": _social_link(raw.get("soundcloud")),
            "discogs": _social_link(raw.get("discogs")),
        },
        "image": _str(raw.get("imageUrl")),
        "follower_count": _count(raw.get("followerCount")),
        "artists_count": len(artists),
        "artists": artists,
        "reviews_count": len(reviews),
        "reviews": reviews,
    }


# ---- search --------------------------------------------------------------------------

def _location_slug(content_url):
    """'/guide/uk/london' -> 'uk/london' (what a `location` param takes)."""
    parts = [part for part in (content_url or "").split("/") if part]
    return "/".join(parts[1:3]).lower() if len(parts) >= 3 else None


def parse_search_row(raw):
    """A row of the site search: what it is, where it is and its link. An
    event row also names its venue and its start (the venue's clock); a
    location row carries the slug a `location` param takes."""
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    kind = _str(raw.get("searchType"))
    public = refs.SEARCH_TYPE_OF.get(kind, _snake(kind))
    is_location = public == "location"
    is_event = public == "event"
    return {
        "type": public,
        "id": _id(raw.get("id")),
        "name": _str(raw.get("value")),
        "link": refs.site_link(raw.get("contentUrl")),
        "image": _str(raw.get("imageUrl")),
        "location_slug": _location_slug(raw.get("contentUrl")) if is_location else None,
        "area_name": _str(raw.get("areaName")),
        "country_name": _str(raw.get("countryName")),
        "country_code": (_str(raw.get("countryCode")) or "").upper() or None,
        "venue_name": _str(raw.get("clubName")) if is_event else None,
        "venue_link": refs.site_link(raw.get("clubContentUrl")) if is_event else None,
        "start_time": _local_time(raw.get("date")) if is_event else None,
        "is_past": kind == "PASTEVENT" if is_event else None,
        "score": raw.get("score") if isinstance(raw.get("score"), (int, float)) and not isinstance(raw.get("score"), bool) else None,
    }


def parse_search(rows):
    return _rows(rows, parse_search_row)


# ---- the reference lists -------------------------------------------------------------

def _location_area(raw, country_code):
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    population = _count(raw.get("population"))
    return {
        "id": _id(raw.get("id")),
        "name": _str(raw.get("name")),
        "slug": _area_slug(raw, country_code),
        "link": refs.events_link(country_code, _str(raw.get("urlName"))),
        "parent_id": _id(raw.get("parentId")),
        "is_whole_country": bool(raw.get("isCountry")),
        "timezone": _str(raw.get("ianaTimeZone")),
        "population": population if population and population > 0 else None,
        "coordinates": _coordinates(raw.get("location")),
        "events_count": _count(raw.get("eventsCount")),
        "venues_count": _count(raw.get("venuesCount")),
    }


def parse_location_country(raw):
    """A country of locations/list with its areas. The list of areas is
    flat: a sub-area (Munich) stands beside its parent (Bavaria) and names
    it in `parent_id`. A small country has one area for all of it
    (`is_whole_country`)."""
    country = parse_country(raw)
    if not country:
        return None
    currency = as_dict(raw.get("currency"))
    areas = [row for row in (_location_area(area, country["code"]) for area in as_list(raw.get("areas"))) if row]
    return {
        **country,
        "link": refs.events_link(country["code"]),
        "is_top_country": bool(raw.get("topCountry")),
        "has_ticket_sales": bool(raw.get("ticketsEnabled")),
        "currency": _str(currency.get("code")),
        "currency_symbol": _str(currency.get("symbol")),
        "areas_count": len(areas),
        "areas": areas,
    }


def parse_locations(rows):
    return _rows(rows, parse_location_country)


def parse_genres(rows):
    return _rows(rows, _genre)
