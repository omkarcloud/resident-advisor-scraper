"""Offline tests for the Resident Advisor parsers and reference resolvers.

    python -m pytest resident_advisor/test_parsers.py -q

Fixtures are real answers of ra.co/graphql to queries.py's documents,
captured 2026-12-04 (resident_advisor/fixtures/, listed in parsers.py's
docstring). No network.
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from resident_advisor import parsers as P, refs  # noqa: E402

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    """The `data` of a saved answer."""
    path = os.path.join(FX, name)
    opener = gzip.open if name.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)["data"]


def event(name):
    return P.parse_event(fixture(name)["event"])


EVENT_FIXTURES = ["event_new_ticketing.json", "event_legacy_tickets.json", "event_ticket_steps.json",
                  "event_ticket_groups.json", "event_festival.json", "event_pick.json", "event_child_events.json",
                  "event_secret_venue.json", "event_not_yet_on_sale.json", "event_no_tickets.json",
                  "event_past_2019.json", "event_old_2003.json"]

EVENT_KEYS = ["id", "title", "link", "date", "start_time", "end_time", "start_time_utc", "end_time_utc", "timezone",
              "time_text", "is_festival", "is_multi_day", "is_pick", "is_ticketed", "cost", "minimum_age",
              "description", "lineup", "artists", "genres", "venue", "has_secret_venue", "secret_venue_reveal",
              "area", "promoters", "interested_count", "image", "images", "flyer_front", "flyer_back", "pick",
              "promotional_links", "player_links", "set_times", "child_events", "ticketing", "admin", "posted_at",
              "created_at", "updated_at"]

TICKET_KEYS = ["id", "title", "description", "group", "step", "status", "sale_status", "is_sold_out", "is_add_on",
               "price", "fee", "promo_price", "promo_fee", "price_type", "currency", "min_per_order", "max_per_order",
               "on_sale_from", "on_sale_until", "created_at", "updated_at"]


def leaves(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)
    else:
        yield value


# ---- every event fixture: one shape ----------------------------------------------------

@pytest.mark.parametrize("name", EVENT_FIXTURES)
def test_every_event_has_the_same_keys_in_the_same_order(name):
    row = event(name)
    assert list(row) == EVENT_KEYS
    assert row["id"] and row["link"] == f"https://ra.co/events/{row['id']}"
    assert list(row["ticketing"]) == ["system", "currency", "is_available", "is_resale_active", "presale_status",
                                      "count", "tickets", "groups", "steps"]
    assert row["ticketing"]["count"] == len(row["ticketing"]["tickets"])
    for ticket in row["ticketing"]["tickets"]:
        assert list(ticket) == TICKET_KEYS
    for value in leaves(row):                       # no markup, no empty strings, no site internals
        if isinstance(value, str):
            assert value.strip() and "<artist" not in value and "__typename" not in value


@pytest.mark.parametrize("name", EVENT_FIXTURES)
def test_event_times_are_the_venue_clock_and_utc(name):
    row = event(name)
    assert len(row["date"]) == 10
    if row["start_time"]:
        assert len(row["start_time"]) == 19 and row["start_time_utc"].endswith("Z") and row["timezone"]
        assert row["end_time_utc"] >= row["start_time_utc"]
    for key in ("posted_at", "created_at", "updated_at"):
        assert row[key] is None or row[key].endswith("Z")


# ---- events: one by one -----------------------------------------------------------------

def test_event_on_the_older_ticket_list():
    row = event("event_legacy_tickets.json")
    assert row["id"] == "2215900"
    assert row["title"].startswith("MILLIAMPERE x BZZ BZZ")
    assert row["date"] == "2026-12-04"
    assert (row["start_time"], row["end_time"]) == ("2026-12-04T23:00:00", "2026-12-05T09:00:00")
    assert (row["start_time_utc"], row["end_time_utc"]) == ("2026-12-04T22:00:00Z", "2026-12-05T08:00:00Z")
    assert row["timezone"] == "Europe/Berlin"
    assert row["is_ticketed"] is True and row["is_multi_day"] is False and row["is_pick"] is False
    assert row["cost"] == "10 - 25" and row["minimum_age"] == 18
    assert row["lineup"].splitlines()[:3] == ["DJ DRECKISCH", "JOKESONYOU", "CADZOW"]
    assert row["artists"][0] == {
        "id": "146992", "name": "DJ DRECKISCH", "slug": "djdreckisch", "link": "https://ra.co/dj/djdreckisch",
        "image": "https://static.ra.co/images/profiles/square/djdreckisch.jpg?dateUpdated=1793967958703",
        "follower_count": 1941, "country": {"id": "12", "name": "Germany", "code": "DE", "iso_code": "DEU"}}
    assert [genre["slug"] for genre in row["genres"]] == ["trance", "techno"]
    assert row["venue"] == {
        "id": "17071", "name": "Lokschuppen Berlin", "link": "https://ra.co/clubs/17071",
        "address": "Warschauer Brücke, Revaler Straße 99 Zugang über, 10245 Berlin, Germany",
        "is_tba": False, "is_closed": False, "capacity": None,
        "coordinates": {"latitude": 52.507473, "longitude": 13.452055}}
    assert row["area"] == {
        "id": "34", "name": "Berlin", "slug": "de/berlin", "link": "https://ra.co/events/de/berlin",
        "parent_id": None, "is_whole_country": False, "timezone": "Europe/Berlin",
        "country": {"id": "12", "name": "Germany", "code": "DE", "iso_code": "DEU"}}
    assert [promoter["name"] for promoter in row["promoters"]] == ["Lokschuppen Berlin", "MILLIAMPERE"]
    assert row["interested_count"] == 612
    assert row["image"] == row["images"][0]["link"] == "https://images.ra.co/b9a97c80e718078f0faee7c99b208120f0a2c7c7.png"
    assert row["images"][0]["type"] == "flyer_front"
    assert row["promotional_links"][0]["title"] == "Instagram"
    assert row["promotional_links"][0]["link"].startswith("https://www.instagram.com/milliampere.bln")
    assert row["player_links"] == [{"id": "559460", "service": "Full Media Url",
                                    "link": "https://soundcloud.com/millirecs", "source_id": None}]
    assert row["set_times"] is None                 # the site's NONE: no set times were entered
    assert row["admin"] == {"id": "7219668", "username": "YEDM"}
    assert row["posted_at"] == "2025-07-15T20:01:26Z" and row["updated_at"] == "2026-11-23T14:20:37Z"
    ticketing = row["ticketing"]
    assert ticketing["system"] == "legacy" and ticketing["currency"] == "EUR" and ticketing["is_available"] is True
    assert ticketing["groups"] == [] and ticketing["steps"] == []
    first = ticketing["tickets"][0]
    assert first == {
        "id": "1303555", "title": "Blind Ticket", "description": None, "group": None, "step": None,
        "status": "sold_out", "sale_status": None, "is_sold_out": True, "is_add_on": False,
        "price": 11.1, "fee": 0, "promo_price": None, "promo_fee": None, "price_type": "price", "currency": "EUR",
        "min_per_order": None, "max_per_order": None,
        "on_sale_from": "2026-04-10T16:00:00Z", "on_sale_until": "2026-12-05T08:00:00Z",
        "created_at": "2026-04-10T16:28:05Z", "updated_at": None}
    assert {ticket["status"] for ticket in ticketing["tickets"]} <= {"available", "sold_out", "no_longer_on_sale", "not_yet_on_sale"}


def test_event_on_the_newer_ticket_list():
    row = event("event_new_ticketing.json")
    assert row["id"] == "2570959" and row["is_multi_day"] is True
    assert row["date"] == "2026-12-02" and row["end_time"] == "2026-12-04T22:00:00"
    assert row["cost"] is None                      # the site's ""
    assert row["is_ticketed"] is True               # the site's own flag is false for the newer list: the tiers say so
    ticketing = row["ticketing"]
    assert ticketing["system"] == "entire" and ticketing["currency"] == "EUR"
    assert ticketing["count"] == len(ticketing["tickets"]) >= 4
    tier = ticketing["tickets"][0]
    assert tier["title"] == "Festival pass : December 2 - 4"
    assert tier["price"] == 49.7 and tier["currency"] == "EUR" and tier["price_type"] == "price"
    assert tier["status"] == "sold_out" and tier["sale_status"] == "sale_end"
    assert tier["on_sale_from"] == "2026-10-27T21:00:00Z" and tier["on_sale_until"] == "2026-12-02T22:59:00Z"
    assert (tier["min_per_order"], tier["max_per_order"]) == (1, 10)
    assert tier["group"] is None and tier["step"] is None


def test_event_whose_tickets_come_in_steps_and_groups():
    ticketing = event("event_ticket_steps.json")["ticketing"]
    assert [step["name"] for step in ticketing["steps"]][:2] == ["Accommodation", "Transportation"]
    assert ticketing["steps"][0]["description"].startswith("From large forest cabins")
    group = ticketing["groups"][0]
    assert group["name"] == "RukaVillage" and group["step"] == "Accommodation"
    assert group["image"].startswith("https://images.ra.co/")
    ticket = ticketing["tickets"][0]
    assert ticket["group"] == "RukaVillage" and ticket["step"] == "Accommodation"
    assert ticket["price"] == 510 and ticket["status"] == "sold_out" and ticket["is_sold_out"] is True
    assert ticket["max_per_order"] is None          # the site's 0 for a tier that is sold out
    assert {t["step"] for t in ticketing["tickets"]} >= {"Accommodation", "Transportation", None}
    assert all(t["group"] for t in ticketing["tickets"])
    assert ticketing["is_available"] is True


def test_event_whose_tickets_come_in_groups():
    ticketing = event("event_ticket_groups.json")["ticketing"]
    assert ticketing["steps"] == [] and ticketing["groups"]
    assert {ticket["group"] for ticket in ticketing["tickets"]} == {group["name"] for group in ticketing["groups"]
                                                                   if any(t["group"] == group["name"] for t in ticketing["tickets"])}


def test_ra_pick_and_images():
    row = event("event_pick.json")
    assert row["is_pick"] is True
    assert row["pick"]["text"] and row["pick"]["author"]["username"]
    assert row["pick"]["author"]["is_contributor"] in (True, False)
    assert len(row["images"]) == 2 and row["images"][0]["link"].startswith("https://")


def test_event_made_of_other_events():
    row = event("event_child_events.json")
    assert len(row["child_events"]) >= 3
    child = row["child_events"][0]
    assert list(child) == ["id", "title", "link", "date", "start_time", "end_time", "start_time_utc",
                           "end_time_utc", "is_ticketed"]
    assert child["link"] == f"https://ra.co/events/{child['id']}" and child["start_time_utc"].endswith("Z")


def test_secret_venue_has_no_place_yet():
    row = event("event_secret_venue.json")
    assert row["has_secret_venue"] is True and row["secret_venue_reveal"] is None
    assert row["venue"]["is_tba"] is True
    assert row["venue"]["coordinates"] is None       # the site's 0 / 0
    assert row["venue"]["address"] is None


def test_tickets_that_go_on_sale_later():
    statuses = {ticket["status"] for ticket in event("event_not_yet_on_sale.json")["ticketing"]["tickets"]}
    assert "not_yet_on_sale" in statuses


def test_event_with_no_tickets_keeps_the_ticket_block():
    row = event("event_no_tickets.json")
    assert row["pick"] is None and row["player_links"] == [] and row["child_events"] == []
    assert row["ticketing"] == {"system": "legacy", "currency": None, "is_available": False, "is_resale_active": False,
                                "presale_status": None, "count": 0, "tickets": [], "groups": [], "steps": []}
    assert row["is_ticketed"] is False and row["cost"] == "110"


def test_event_of_2003_has_a_day_but_no_times():
    row = event("event_old_2003.json")
    assert row["date"] == "2003-12-25"
    assert row["start_time"] is None and row["end_time"] is None and row["start_time_utc"] is None
    assert row["time_text"] == "tba" and row["cost"] == "tba"
    assert row["lineup"].startswith("saal\n\nBen Klock | Marek Hemmann (live)")
    assert row["image"] is None and row["images"] == [] and row["updated_at"] is None
    assert row["promoters"] == [] and row["genres"] == [] and row["ticketing"]["tickets"] == []


def test_event_that_does_not_exist():
    assert fixture("event_not_found.json") == {"event": None}
    assert P.parse_event(None) is None and P.parse_event({}) is None


def test_events_by_ids_leaves_out_the_unknown_one():
    rows = P.parse_events(fixture("events_by_ids.json")["events"])
    assert sorted(row["id"] for row in rows) == ["2215900", "2570959"]
    assert all(list(row) == EVENT_KEYS for row in rows)


# ---- event lists ------------------------------------------------------------------------

def test_event_search_page():
    parsed = P.parse_event_listings(fixture("event_listings_berlin.json.gz")["eventListings"])
    assert len(parsed["events"]) == 100 and parsed["total_count"] == 1817
    first = parsed["events"][0]
    assert list(first) == ["listing_date", *EVENT_KEYS]
    assert first["listing_date"] == "2026-12-04" and first["area"]["slug"] == "de/berlin"
    assert [row["listing_date"] for row in parsed["events"]] == sorted(row["listing_date"] for row in parsed["events"])
    assert parsed["facets"]["event_types"] == [{"type": "club_night", "count": 889}, {"type": "day_party", "count": 46}]
    assert parsed["facets"]["genres"][0] == {"name": "Acid", "slug": "acid", "count": 9}
    assert sum(1 for row in parsed["events"] if row["ticketing"]["tickets"]) > 30


def test_event_search_page_past_the_end_and_with_no_match():
    past = P.parse_event_listings(fixture("event_listings_past_end.json")["eventListings"])
    assert past["events"] == [] and past["total_count"] == 1817
    none = P.parse_event_listings(fixture("event_listings_none.json")["eventListings"])
    assert none == {"events": [], "total_count": 0, "facets": {"genres": [], "event_types": []}}
    assert P.parse_event_listings(None)["events"] == []


def test_a_total_of_minus_one_is_no_total():
    assert P.parse_event_listings({"data": [], "totalResults": -1})["total_count"] is None
    assert P.parse_profile_events({"data": None, "totalResults": -1})["total_count"] is None


def test_venue_events():
    parsed = P.parse_profile_events(fixture("venue_events_upcoming.json.gz")["listing"])
    assert len(parsed["events"]) == parsed["total_count"] == 19
    assert all(row["venue"]["id"] == "5031" for row in parsed["events"])
    assert parsed["years"] == [2027, 2026] and parsed["countries"] == []


def test_artist_events_with_years_and_countries():
    parsed = P.parse_profile_events(fixture("artist_events_past_us.json.gz")["listing"])
    assert len(parsed["events"]) == parsed["total_count"] == 93
    assert all(row["area"]["country"]["code"] == "US" for row in parsed["events"])
    assert any(artist["id"] == "966" for artist in parsed["events"][0]["artists"])
    assert parsed["years"][0] == 2026 and parsed["years"] == sorted(parsed["years"], reverse=True)
    assert {"code": "US", "name": "United States of America"} in parsed["countries"]


def test_profile_events_past_the_end_and_of_an_unknown_profile():
    past = P.parse_profile_events(fixture("profile_events_past_end.json")["listing"])
    assert past["events"] == [] and past["total_count"] == 19           # "data": null
    unknown = P.parse_profile_events(fixture("profile_events_unknown_venue.json")["listing"])
    assert unknown["events"] == [] and unknown["total_count"] == 0     # the same answer as a venue with no events


# ---- venues -----------------------------------------------------------------------------

VENUE_KEYS = ["id", "name", "link", "is_closed", "is_tba", "address", "coordinates", "area", "website", "phone",
              "capacity", "description", "is_described_by_ra", "logo", "photo", "follower_count",
              "events_this_year_count", "top_artists"]


def test_venue():
    row = P.parse_venue(fixture("venue.json")["venue"])
    assert list(row) == VENUE_KEYS
    assert row["id"] == "5031" and row["name"] == "Berghain | Panorama Bar | Säule"
    assert row["link"] == "https://ra.co/clubs/5031"
    assert row["address"] == "70 Am Wriezener Bahnhof; Friedrichshain; 10243 Berlin; Germany"
    assert row["coordinates"] == {"latitude": 52.511118, "longitude": 13.443025}
    assert row["website"] == "http://www.berghain.de" and row["phone"] is None
    assert row["capacity"] == 1500 and row["is_described_by_ra"] is True
    assert row["description"].startswith("Sitting in a dusty lot on the border of Kreuzberg")
    assert "<" not in row["description"]
    assert row["area"]["slug"] == "de/berlin" and row["area"]["timezone"] == "Europe/Berlin"
    assert row["follower_count"] > 40000 and row["events_this_year_count"] > 100
    assert len(row["top_artists"]) == 5 and row["top_artists"][0]["slug"] == "nd_baumecker"
    assert "country" not in row["top_artists"][0]


def test_venue_sparse_and_closed():
    sparse = P.parse_venue(fixture("venue_sparse.json")["venue"])
    assert list(sparse) == VENUE_KEYS
    assert sparse["capacity"] == 100 and sparse["phone"] is None
    assert sparse["coordinates"] == {"latitude": 52, "longitude": 13}      # the site keeps some rounded to whole degrees
    closed = P.parse_venue(fixture("venue_closed.json")["venue"])
    assert closed["is_closed"] is True and list(closed) == VENUE_KEYS


def test_venue_that_does_not_exist():
    assert fixture("venue_not_found.json") == {"venue": None}
    assert P.parse_venue(None) is None


def test_venue_rows():
    rows = P.parse_venues(fixture("venues_berlin_popular.json")["venues"])
    assert len(rows) == 20
    assert list(rows[0]) == ["id", "name", "link", "is_closed", "address", "coordinates", "website", "phone",
                             "capacity", "logo", "follower_count", "events_this_year_count"]
    assert rows[0]["website"] == "http://www.berghain.de" and rows[0]["phone"] is None      # the site's ""
    assert sum(1 for row in rows if row["website"]) == 20 and sum(1 for row in rows if row["phone"]) == 7
    assert all(row["link"].startswith("https://ra.co/clubs/") and row["is_closed"] is False for row in rows)
    closed = P.parse_venues(fixture("venues_berlin_closed.json.gz")["venues"])
    assert len(closed) == 312 and all(row["is_closed"] for row in closed)
    assert P.parse_venues(fixture("venues_unknown_area.json")["venues"]) == []


def test_a_cost_that_only_fills_the_box_is_null():
    for filler in ("-", "?", " – ", "n/a", "N/A", "na", "", None):
        assert P._cost(filler) is None, filler
    for said in ("Free", "TBA", "10 - 25", "12/15/18", "25€ + BF", "Бесплатно", "入場無料"):
        assert P._cost(said) == said


def test_what_only_fills_a_box_is_null():
    for filler in ("N/A", "n/a", "-", " ? "):
        assert P._filled(filler) is None and P._lineup(filler) is None, filler
    assert P._filled("(646) 898-7927") == "(646) 898-7927" and P._filled("WARP123") == "WARP123"
    assert P._lineup("<artist id=\"1\">A</artist>\n-\nB") == "A\n-\nB"        # a dash inside a lineup stays
    venue = dict(fixture("venues_berlin_popular.json")["venues"][0], phone="N/A")
    assert P.parse_venue_row(venue)["phone"] is None
    assert P.parse_venue(dict(fixture("venue.json")["venue"], phone="n/a"))["phone"] is None
    event = dict(fixture("event_pick.json")["event"], lineup="N/A")
    assert P.parse_event(event)["lineup"] is None
    label = fixture("label.json")["label"]
    label = dict(label, reviews=[dict(label["reviews"][0], catalogue="N/A")])
    assert P.parse_label(label)["reviews"][0]["catalogue"] is None


def test_set_times():
    assert P._set_times({"status": "NONE", "lineup": None}) is None and P._set_times(None) is None
    assert P._set_times({"status": "PASSED", "lineup": None}) == {"status": "passed", "lineup": None}
    assert P._set_times({"status": "PUBLIC", "lineup": "<artist id=\"1\">A</artist> 23:00"}) == {
        "status": "public", "lineup": "A 23:00"}
    past = P.parse_profile_events(fixture("artist_events_past_us.json.gz")["listing"])["events"]
    assert [event["set_times"] for event in past if event["id"] == "1746820"] == [{"status": "passed", "lineup": None}]


# ---- artists ----------------------------------------------------------------------------

ARTIST_KEYS = ["id", "name", "slug", "link", "status", "first_name", "last_name", "aliases", "pronouns", "image",
               "cover_image", "area", "country", "resident_country", "website", "booking_details", "social",
               "follower_count", "upcoming_events_count", "biography", "first_event", "venues_most_played",
               "regions_most_played", "related_artists", "labels"]


def test_artist():
    row = P.parse_artist(fixture("artist.json")["artist"])
    assert list(row) == ARTIST_KEYS
    assert (row["id"], row["name"], row["slug"]) == ("966", "Ben Klock", "benklock")
    assert row["link"] == "https://ra.co/dj/benklock" and row["status"] == "top_1000"
    assert (row["first_name"], row["last_name"]) == ("Ben", "Klock")
    assert row["aliases"] == "Dettmann | Klock" and row["pronouns"] is None
    assert row["website"] == "http://www.klockworks.de/"
    assert row["booking_details"] == "Catherine Stoy, catherine@circle-booking.com\nhttps://circle-booking.com/ben-klock"
    assert row["social"] == {
        "facebook": "https://www.facebook.com/60928281674", "instagram": "https://www.instagram.com/ben_klock",
        "twitter": "https://www.twitter.com/BenKlock", "soundcloud": "https://www.soundcloud.com/ben-klock",
        "bandcamp": "https://benklock.bandcamp.com",
        "discogs": "https://www.discogs.com/artist/77025-Ben-Klock"}       # the site writes artist//77025
    assert row["country"] == row["resident_country"] == {"id": "12", "name": "Germany", "code": "DE", "iso_code": "DEU"}
    assert row["biography"]["summary"].startswith("Having become a Berghain resident in 2005")
    assert len(row["biography"]["text"]) > 500
    assert row["first_event"] == {
        "id": "135500", "title": "Christmas on Muna", "link": "https://ra.co/events/135500", "date": "2003-12-25",
        "venue": {"id": "5798", "name": "Muna", "link": "https://ra.co/clubs/5798"},
        "area": {"id": "210", "name": "Jena", "slug": "de/jena", "link": "https://ra.co/events/de/jena",
                 "country": {"id": "12", "name": "Germany", "code": "DE", "iso_code": "DEU"}}}
    assert row["venues_most_played"][0]["id"] == "5031" and row["venues_most_played"][0]["area"]["slug"] == "de/berlin"
    assert row["regions_most_played"][0]["slug"] == "de/berlin" and len(row["regions_most_played"]) == 20
    assert len(row["related_artists"]) == 50 and row["related_artists"][0]["name"] == "Marcel Dettmann"
    assert row["labels"][0] == {"id": "737", "name": "BPitch", "link": "https://ra.co/labels/737",
                                "image": "https://static.ra.co/images/labels/bpitchcontrol.jpg?dateUpdated=1697450063887",
                                "follower_count": 6462}
    assert row["follower_count"] > 50000


def test_artist_sparse():
    row = P.parse_artist(fixture("artist_sparse.json")["artist"])
    assert list(row) == ARTIST_KEYS
    assert row["status"] == "regional" and row["first_name"] is None and row["aliases"] is None
    assert row["website"] is None and row["booking_details"] is None and row["cover_image"] is None
    assert row["social"]["facebook"] is None and row["social"]["instagram"] == "https://www.instagram.com/aprs_music"
    assert row["first_event"]["venue"] == {"id": "208127", "name": "TBA", "link": None}
    assert row["upcoming_events_count"] == 0


def test_artist_that_does_not_exist_and_the_head_of_a_list():
    assert fixture("artist_not_found.json") == {"artist": None}
    assert P.parse_artist(None) is None
    assert P.parse_artist_name(fixture("artist_name.json")["artist"]) == {
        "id": "966", "name": "Ben Klock", "slug": "benklock", "link": "https://ra.co/dj/benklock"}
    assert P.parse_profile_name(fixture("venue_name.json")["venue"]) == {
        "id": "5031", "name": "Berghain | Panorama Bar | Säule", "link": "https://ra.co/clubs/5031"}
    assert P.parse_profile_name(fixture("promoter_name.json")["promoter"]) == {
        "id": "8711", "name": "Tresor Club", "link": "https://ra.co/promoters/8711"}
    assert P.parse_profile_name(None) is None


# ---- promoters --------------------------------------------------------------------------

PROMOTER_KEYS = ["id", "name", "link", "is_festival", "has_ticket_access", "venue_id", "area", "description",
                 "website", "email", "social", "logo", "cover_image", "follower_count", "upcoming_events_count"]


def test_promoter():
    row = P.parse_promoter(fixture("promoter.json")["promoter"])
    assert list(row) == PROMOTER_KEYS
    assert (row["id"], row["name"]) == ("108906", "lowpass")
    assert row["description"] == "Music events in intimate venues."
    assert row["website"] == "https://www.instagram.com/lowpass_collective/"
    assert row["email"] is None and row["venue_id"] is None                # the site's "0"
    assert row["social"]["instagram"] == "https://instagram.com/lowpass_collective"   # from the page's list of links
    assert set(row["social"]) == {"facebook", "instagram", "twitter", "youtube", "soundcloud", "telegram", "discord"}
    assert row["logo"].startswith("https://static.ra.co/images/promoter/de-lowpass.jpg")
    assert row["area"]["slug"] == "de/berlin" and row["follower_count"] == 155


def test_promoter_tresor_and_not_found():
    row = P.parse_promoter(fixture("promoter_tresor.json")["promoter"])
    assert list(row) == PROMOTER_KEYS
    assert row["website"] == "https://tresorberlin.com" and row["description"] is None
    assert row["social"]["youtube"] == "https://youtube.com/UCTy2NM-Gdpmz_1667ZXoZ6A"
    assert row["upcoming_events_count"] > 0
    assert fixture("promoter_not_found.json") == {"promoter": None}
    assert P.parse_promoter(None) is None


def test_promoter_rows():
    rows = P.parse_promoters(fixture("promoters_berlin_popular.json")["promoters"])
    assert len(rows) == 20
    assert list(rows[0]) == ["id", "name", "link", "is_festival", "website", "logo", "follower_count",
                             "upcoming_events_count"]
    assert sum(1 for row in rows if row["link"].startswith("https://ra.co/promoters/")) == 19
    # a venue's own promoter account links to the venue's page
    assert next(row for row in rows if row["id"] == "1039")["link"] == "https://ra.co/clubs/5031"


# ---- labels -----------------------------------------------------------------------------

def test_label():
    row = P.parse_label(fixture("label.json")["label"])
    assert list(row) == ["id", "name", "link", "area", "established", "established_year", "description", "website",
                         "social", "image", "follower_count", "artists_count", "artists", "reviews_count", "reviews"]
    assert (row["id"], row["name"], row["link"]) == ("1", "Bedrock Records", "https://ra.co/labels/1")
    assert row["established"] == "1999" and row["established_year"] == 1999
    assert row["website"] == "https://www.bedrock.uk.net"
    assert row["social"] == {"facebook": "https://www.facebook.com/bedrockrecords", "twitter": None,
                             "soundcloud": None, "discogs": "https://www.discogs.com/label/Bedrock+Records"}
    assert row["area"]["slug"] == "uk/london" and row["area"]["country"]["code"] == "UK"
    assert row["artists_count"] == len(row["artists"]) == 272
    assert row["artists"][0]["name"] == "John Digweed" and row["artists"][0]["slug"] == "digweed"
    assert row["reviews_count"] == len(row["reviews"]) == 64
    assert row["reviews"][0] == {
        "id": "11111", "title": "JD/NM/GJ - Trezz", "link": "https://ra.co/reviews/11111", "type": "single",
        "is_recommended": False, "summary": None,
        "image": "https://static.ra.co/images/reviews/2012/bedrockrecords-digi22.jpg",
        "release_date": "June 2012", "catalogue": "BEDDIGI22", "label": None,
        "published_at": "2012-06-14T19:00:49Z"}
    assert {review["type"] for review in row["reviews"]} == {"single", "album", "event"}
    assert fixture("label_not_found.json") == {"label": None} and P.parse_label(None) is None
    unset = P.parse_label(dict(fixture("label.json")["label"], dateEstablished="0"))
    assert unset["established"] is None and unset["established_year"] is None


# ---- search -----------------------------------------------------------------------------

def test_search():
    rows = P.parse_search(fixture("search_berghain.json")["search"])
    assert [row["type"] for row in rows] == ["event", "event", "event", "venue", "venue", "promoter"]
    assert list(rows[0]) == ["type", "id", "name", "link", "image", "location_slug", "area_name", "country_name",
                             "country_code", "venue_name", "venue_link", "start_time", "is_past", "score"]
    event_row = rows[1]
    assert event_row["link"] == "https://ra.co/events/2550430" and event_row["venue_name"] == "Kantine am Berghain"
    assert event_row["venue_link"] == "https://ra.co/clubs/8742" and event_row["start_time"] == "2026-12-17T19:00:00"
    assert event_row["is_past"] is False and event_row["area_name"] == "Berlin"
    venue = rows[3]
    assert venue["id"] == "5031" and venue["link"] == "https://ra.co/clubs/5031"
    assert venue["venue_name"] is None and venue["start_time"] is None and venue["is_past"] is None


def test_search_of_places_and_of_nothing():
    rows = P.parse_search(fixture("search_areas.json")["search"])
    assert rows[0]["type"] == "location" and rows[0]["id"] == "13" and rows[0]["name"] == "London"
    assert rows[0]["location_slug"] == "uk/london" and rows[0]["country_code"] == "UK"
    assert P.parse_search(fixture("search_nothing.json")["search"]) == []


# ---- the reference lists ----------------------------------------------------------------

def test_locations():
    countries = P.parse_locations(fixture("locations.json.gz")["countries"])
    assert len(countries) == 202 and sum(country["areas_count"] for country in countries) == 645
    germany = next(country for country in countries if country["code"] == "DE")
    assert list(germany) == ["id", "name", "code", "iso_code", "link", "is_top_country", "has_ticket_sales",
                             "currency", "currency_symbol", "areas_count", "areas"]
    assert germany["name"] == "Germany" and germany["iso_code"] == "DEU" and germany["currency"] == "EUR"
    assert germany["link"] == "https://ra.co/events/de/all" and germany["is_top_country"] is True
    berlin = next(area for area in germany["areas"] if area["id"] == "34")
    assert list(berlin) == ["id", "name", "slug", "link", "parent_id", "is_whole_country", "timezone", "population",
                            "coordinates", "events_count", "venues_count"]
    assert berlin["slug"] == "de/berlin" and berlin["link"] == "https://ra.co/events/de/berlin"
    assert berlin["parent_id"] is None and berlin["timezone"] == "Europe/Berlin" and berlin["population"] == 3469000
    assert berlin["coordinates"] == {"latitude": 52.521819, "longitude": 13.401549} and berlin["venues_count"] > 2000
    munich = next(area for area in germany["areas"] if area["slug"] == "de/munich")
    bavaria = next(area for area in germany["areas"] if area["slug"] == "de/bavaria")
    assert munich["parent_id"] == bavaria["id"]
    iceland = next(country for country in countries if country["code"] == "IS")
    assert iceland["areas_count"] == 1 and iceland["areas"][0]["is_whole_country"] is True
    assert iceland["areas"][0]["coordinates"] is None
    uk = next(country for country in countries if country["iso_code"] == "GBR")
    assert uk["code"] == "UK"                       # the site's own code, not the ISO one
    brighton = next(area for area in uk["areas"] if area["slug"] == "uk/brighton")
    assert brighton["population"] is None           # the site's 0


def test_genres():
    genres = P.parse_genres(fixture("genres.json")["genres"])
    assert len(genres) == 70
    assert genres[0] == {"id": "1", "name": "Progressive House", "slug": "progressivehouse",
                         "link": "https://ra.co/music/genre/progressivehouse"}
    assert {"techno", "house", "drumandbass"} <= {genre["slug"] for genre in genres}


# ---- refs -------------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("2570959", "2570959"),
    (" 2570959 ", "2570959"),
    ("https://ra.co/events/2570959", "2570959"),
    ("ra.co/events/2570959?utm=x", "2570959"),
    ("https://www.residentadvisor.net/events/1346286", "1346286"),
    ("https://www.residentadvisor.net/event.aspx?1346286", "1346286"),
    ("HTTPS://RA.CO/EVENTS/2570959/", "2570959"),
])
def test_resolve_event(value, expected):
    assert refs.resolve_event(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "0", "99999999999", "https://example.com/events/1",
                                   "https://ra.co/clubs/5031", "https://ra.co/events/de/berlin"])
def test_resolve_event_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_event(value)


def test_resolve_events():
    assert refs.resolve_events("2570959, https://ra.co/events/2215900 2570959") == ["2570959", "2215900"]
    with pytest.raises(ValueError, match="'abc' is not an event id"):
        refs.resolve_events("2570959,abc")
    with pytest.raises(ValueError, match="At most 100"):
        refs.resolve_events(",".join(str(1000 + i) for i in range(101)))
    assert len(refs.resolve_events(",".join(str(1000 + i) for i in range(100)))) == 100


def test_resolve_venue_promoter_label():
    assert refs.resolve_venue("5031") == refs.resolve_venue("https://ra.co/clubs/5031") == "5031"
    assert refs.resolve_venue("https://www.residentadvisor.net/club.aspx?id=5031") == "5031"
    assert refs.resolve_promoter("https://ra.co/promoters/8711") == refs.resolve_promoter("8711") == "8711"
    assert refs.resolve_label("https://ra.co/labels/1") == refs.resolve_label("1") == "1"
    for resolver, wrong in ((refs.resolve_venue, "https://ra.co/promoters/8711"),
                            (refs.resolve_promoter, "https://ra.co/clubs/5031"),
                            (refs.resolve_label, "bedrock")):
        with pytest.raises(ValueError):
            resolver(wrong)


@pytest.mark.parametrize("value,expected", [
    ("benklock", {"slug": "benklock"}),
    ("BenKlock", {"slug": "benklock"}),
    ("nd_baumecker", {"slug": "nd_baumecker"}),
    ("sana-us", {"slug": "sana-us"}),
    ("https://ra.co/dj/benklock", {"slug": "benklock"}),
    ("https://ra.co/dj/benklock/past-events", {"slug": "benklock"}),
    ("ra.co/dj/2562", {"slug": "2562"}),             # a link names the page, digits or not
    ("966", {"id": "966"}),                          # a bare number is the artist's id
])
def test_resolve_artist(value, expected):
    assert refs.resolve_artist(value) == expected


@pytest.mark.parametrize("value", ["", "ben klock", "https://ra.co/clubs/5031", "https://soundcloud.com/ben-klock"])
def test_resolve_artist_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_artist(value)


@pytest.mark.parametrize("value,expected", [
    ("34", {"area_id": "34"}),
    ("de/berlin", {"country": "de", "area": "berlin"}),
    ("DE/Berlin", {"country": "de", "area": "berlin"}),
    ("https://ra.co/events/de/berlin", {"country": "de", "area": "berlin"}),
    ("https://ra.co/clubs/uk/london", {"country": "uk", "area": "london"}),
    ("https://ra.co/guide/us/newyorkcity", {"country": "us", "area": "newyorkcity"}),
    ("https://ra.co/events/de/berlin?week=2026-12-07", {"country": "de", "area": "berlin"}),
    ("https://ra.co/events/de/all", {"country": "de"}),
    ("https://ra.co/events/de", {"country": "de"}),
    ("de", {"country": "de"}),
    ("GB", {"country": "uk"}),                       # the site writes uk
    ("tr", {"country": "tk"}),
    ("berlin", {"name": "berlin"}),
    ("New York City", {"name": "new york city"}),
    ("germany", {"name": "germany"}),
])
def test_resolve_location(value, expected):
    assert refs.resolve_location(value) == expected


@pytest.mark.parametrize("value", ["", "x", "40000", "https://ra.co/events/2570959", "https://example.com/events/de/berlin",
                                   "de/ber lin", "germany/berlin"])
def test_resolve_location_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_location(value)


def test_keys_and_links():
    assert refs.place_key("New York City") == "newyorkcity" and refs.place_key("São Paulo") == "saopaulo"
    assert refs.place_key("Dortmund / Essen") == "dortmundessen"
    assert refs.genre_key("Drum & Bass") == "drumbass" and refs.genre_key("tech-house") == "techhouse"
    assert refs.site_link("/events/1") == "https://ra.co/events/1" and refs.site_link("") is None
    assert refs.site_link("https://images.ra.co/x.jpg") == "https://images.ra.co/x.jpg"
    assert refs.events_link("DE", "berlin") == "https://ra.co/events/de/berlin"
    assert refs.events_link("DE") == "https://ra.co/events/de/all" and refs.events_link(None) is None
