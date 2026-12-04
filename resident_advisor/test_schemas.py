"""Offline tests for the /resident-advisor/* request schemas: the forms
each param accepts, the ones it refuses and what the refusal says.

    python -m pytest resident_advisor/test_schemas.py -q
"""
import os
import sys
from datetime import date

import pytest
from marshmallow import ValidationError

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from resident_advisor import schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

TODAY = date.today().isoformat()


def error_of(schema, query):
    data, body = load_query(schema, query)
    assert data is None, f"{query} was accepted: {data}"
    return body["error"]


# ---- events/search ----------------------------------------------------------------------

def test_events_search_defaults():
    assert schemas.EventsSearchSchema().load({}) == {
        "location": None, "query": None, "date_from": TODAY, "date_to": None, "genre": None, "event_type": None,
        "picks_only": False, "latitude": None, "longitude": None, "radius_km": None, "sort": "date", "page": 1}


def test_events_search_accepts():
    loaded = schemas.EventsSearchSchema().load({
        "location": "https://ra.co/events/de/berlin", "query": "  klubnacht ", "date_from": "2019-06-01",
        "date_to": "2019-06-30", "genre": "Drum & Bass", "event_type": "Festival", "picks_only": "true",
        "sort": "POPULAR", "page": "3"})
    assert loaded["location"] == {"country": "de", "area": "berlin"}
    assert loaded["query"] == "klubnacht" and loaded["genre"] == "Drum & Bass"
    assert (loaded["date_from"], loaded["date_to"]) == ("2019-06-01", "2019-06-30")
    assert loaded["event_type"] == "festival" and loaded["picks_only"] is True
    assert loaded["sort"] == "popular" and loaded["page"] == 3
    near = schemas.EventsSearchSchema().load({"latitude": "48.8566", "longitude": "2.3522", "radius_km": "5"})
    assert (near["latitude"], near["longitude"], near["radius_km"]) == (48.8566, 2.3522, 5.0)
    for location, expected in (("34", {"area_id": "34"}), ("gb", {"country": "uk"}), ("London", {"name": "london"})):
        assert schemas.EventsSearchSchema().load({"location": location})["location"] == expected


def test_an_empty_optional_param_is_the_absent_one():
    loaded = schemas.EventsSearchSchema().load({"location": "", "page": "", "sort": "", "date_from": "", "picks_only": ""})
    assert loaded["location"] is None and loaded["page"] == 1 and loaded["sort"] == "date"
    assert loaded["date_from"] == TODAY and loaded["picks_only"] is False


@pytest.mark.parametrize("query,says", [
    ({"sort": "cheapest"}, "sort: Must be one of: date, date_desc, popular, newest, title."),
    ({"event_type": "rave"}, "event_type: Must be one of: club_night, festival, day_party."),
    ({"date_from": "04/12/2026"}, "date_from: Must be a date as YYYY-MM-DD"),
    ({"date_from": "2026-12-10", "date_to": "2026-12-01"}, "date_to: Must not be before date_from."),
    ({"latitude": "48.85"}, "longitude: latitude and longitude go together."),
    ({"longitude": "2.35"}, "latitude: latitude and longitude go together."),
    ({"radius_km": "5"}, "radius_km: Needs latitude and longitude."),
    ({"latitude": "95", "longitude": "2"}, "latitude:"),
    ({"latitude": "48", "longitude": "2", "radius_km": "0"}, "radius_km:"),
    ({"page": "101"}, "page:"),
    ({"page": "0"}, "page:"),
    ({"picks_only": "maybe"}, "picks_only: Must be true or false."),
    ({"location": "https://ra.co/events/2570959"}, "location: Must be a ra.co link that names a place"),
    ({"location": "https://www.eventbrite.com/d/germany--berlin/events/"}, "location: Must be a ra.co link."),
    ({"area": "34"}, "area: Unknown field."),
])
def test_events_search_rejects(query, says):
    assert says in error_of(schemas.EventsSearchSchema, query)


# ---- events/details, events/bulk --------------------------------------------------------

def test_event_schema():
    assert schemas.EventSchema().load({"event": "2570959"}) == {"event": "2570959"}
    assert schemas.EventSchema().load({"event": "https://ra.co/events/2570959"}) == {"event": "2570959"}
    assert "event: Missing data for required field." in error_of(schemas.EventSchema, {})
    assert "event: Must not be empty." in error_of(schemas.EventSchema, {"event": " "})
    assert "event: Must be an event id (2570959) or its ra.co link" in error_of(schemas.EventSchema, {"event": "berghain"})
    assert "event: Must be the ra.co link of an event" in error_of(schemas.EventSchema, {"event": "https://ra.co/clubs/5031"})
    assert "Unknown field" in error_of(schemas.EventSchema, {"event": "2570959", "id": "2570959"})


def test_events_bulk_schema():
    loaded = schemas.EventsBulkSchema().load({"events": "2570959, https://ra.co/events/2215900,2570959"})
    assert loaded == {"events": ["2570959", "2215900"]}
    assert "events: 'x1' is not an event id" in error_of(schemas.EventsBulkSchema, {"events": "2570959,x1"})
    many = ",".join(str(2000000 + i) for i in range(101))
    assert "events: At most 100 events in one call (101 given)." in error_of(schemas.EventsBulkSchema, {"events": many})
    assert "events: Missing data for required field." in error_of(schemas.EventsBulkSchema, {})


# ---- the events of a venue, an artist, a promoter ---------------------------------------

def test_venues_events_schema():
    assert schemas.VenuesEventsSchema().load({"venue": "https://ra.co/clubs/5031"}) == {
        "venue": "5031", "period": None, "year": None, "sort": None, "page": 1}
    loaded = schemas.VenuesEventsSchema().load({"venue": "5031", "period": "Past", "year": "2019", "sort": "popular", "page": "2"})
    assert loaded == {"venue": "5031", "period": "past", "year": 2019, "sort": "popular", "page": 2}
    assert "period: Must be one of: upcoming, past, all." in error_of(schemas.VenuesEventsSchema, {"venue": "5031", "period": "soon"})
    assert "sort: Must be one of: date, date_desc, popular." in error_of(schemas.VenuesEventsSchema, {"venue": "5031", "sort": "newest"})
    assert "year:" in error_of(schemas.VenuesEventsSchema, {"venue": "5031", "year": "1975"})
    assert "year:" in error_of(schemas.VenuesEventsSchema, {"venue": "5031", "year": "twenty"})
    assert "venue: Must be the ra.co link of a venue" in error_of(schemas.VenuesEventsSchema, {"venue": "https://ra.co/dj/benklock"})
    assert "Unknown field" in error_of(schemas.VenuesEventsSchema, {"venue": "5031", "country": "de"})


def test_artists_events_schema():
    loaded = schemas.ArtistsEventsSchema().load({"artist": "https://ra.co/dj/BenKlock", "country": "US"})
    assert loaded == {"artist": {"slug": "benklock"}, "country": "US", "period": None, "year": None, "sort": None, "page": 1}
    assert schemas.ArtistsEventsSchema().load({"artist": "966"})["artist"] == {"id": "966"}
    assert "artist: Must be an artist's slug (benklock), id (966) or ra.co link" in error_of(
        schemas.ArtistsEventsSchema, {"artist": "ben klock"})


def test_promoters_events_schema():
    assert schemas.PromotersEventsSchema().load({"promoter": "https://ra.co/promoters/8711", "period": "all"}) == {
        "promoter": "8711", "period": "all", "year": None, "sort": None, "page": 1}
    assert "promoter: Missing data for required field." in error_of(schemas.PromotersEventsSchema, {})


# ---- profiles ---------------------------------------------------------------------------

def test_profile_schemas():
    assert schemas.VenueSchema().load({"venue": "5031"}) == {"venue": "5031"}
    assert schemas.ArtistSchema().load({"artist": "benklock"}) == {"artist": {"slug": "benklock"}}
    assert schemas.PromoterSchema().load({"promoter": "ra.co/promoters/8711"}) == {"promoter": "8711"}
    assert schemas.LabelSchema().load({"label": "https://ra.co/labels/1"}) == {"label": "1"}
    assert "venue: Must be a venue id (5031) or its ra.co link" in error_of(schemas.VenueSchema, {"venue": "berghain"})
    assert "promoter: Must be a promoter id (8711) or its ra.co link" in error_of(schemas.PromoterSchema, {"promoter": "tresor"})
    assert "label: Must be a label id (1) or its ra.co link" in error_of(schemas.LabelSchema, {"label": "bedrock"})
    assert "label: Must be a label id (a number up to 2147483647) or its ra.co link." in error_of(
        schemas.LabelSchema, {"label": "0"})
    assert "Unknown field" in error_of(schemas.VenueSchema, {"venue": "5031", "url": "https://ra.co/clubs/5031"})


# ---- the lists of an area ---------------------------------------------------------------

def test_venues_list_schema():
    assert schemas.VenuesListSchema().load({"location": "de/berlin"}) == {
        "location": {"country": "de", "area": "berlin"}, "sort": "alphabetical", "include_closed": False}
    loaded = schemas.VenuesListSchema().load({"location": "34", "sort": "Popular"})
    assert loaded["sort"] == "popular" and loaded["location"] == {"area_id": "34"}
    assert schemas.VenuesListSchema().load({"location": "34", "include_closed": "1"})["include_closed"] is True
    assert "location: Missing data for required field." in error_of(schemas.VenuesListSchema, {})
    assert "sort: Must be one of: alphabetical, popular." in error_of(schemas.VenuesListSchema, {"location": "34", "sort": "newest"})
    assert "include_closed: The popular list has open venues only" in error_of(
        schemas.VenuesListSchema, {"location": "34", "sort": "popular", "include_closed": "true"})


def test_promoters_list_schema():
    assert schemas.PromotersListSchema().load({"location": "berlin", "sort": ""}) == {
        "location": {"name": "berlin"}, "sort": "alphabetical"}
    assert "Unknown field" in error_of(schemas.PromotersListSchema, {"location": "34", "include_closed": "true"})


# ---- search and the reference lists -----------------------------------------------------

def test_search_all_schema():
    assert schemas.SearchAllSchema().load({"query": " berghain "}) == {"query": "berghain", "types": None}
    assert schemas.SearchAllSchema().load({"query": "tresor", "types": "Venue, promoter,venue"})["types"] == ["venue", "promoter"]
    assert "types: 'club' is not one of: artist, venue, promoter, label, event, location." in error_of(
        schemas.SearchAllSchema, {"query": "tresor", "types": "club"})
    assert "query: Missing data for required field." in error_of(schemas.SearchAllSchema, {})
    assert "query:" in error_of(schemas.SearchAllSchema, {"query": "x" * 101})


def test_locations_and_genres_schemas():
    assert schemas.LocationsSearchSchema().load({"query": "lon"}) == {"query": "lon"}
    assert "query: Must not be empty." in error_of(schemas.LocationsSearchSchema, {"query": " "})
    assert schemas.LocationsListSchema().load({}) == {} and schemas.GenresListSchema().load({}) == {}
    assert "Unknown field" in error_of(schemas.LocationsListSchema, {"country": "de"})
    assert "Unknown field" in error_of(schemas.GenresListSchema, {"page": "2"})


def test_every_param_is_described():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name} has no description"
