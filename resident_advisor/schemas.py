"""Marshmallow request schemas for every /resident-advisor/* route.

ONE param per input (never a sibling `url` / `id` pair):

    event      an event id (2570959) OR a ra.co event link
    events     up to 100 of those, comma-separated
    venue      a venue id (5031) OR a ra.co venue link (ra.co/clubs/5031)
    artist     an artist's slug (benklock), id (966) OR ra.co link
    promoter   a promoter id (8711) OR a ra.co promoter link
    label      a label id (1) OR a ra.co label link
    location   an area id (34), a place as the site's links write it
               (de/berlin), a place or country name (berlin, germany), a
               country code (de) OR a ra.co link that names a place
               (ra.co/events/de/berlin). locations/search and
               locations/list give the values.

A value the site would silently ignore is refused here: an unknown sort,
period, event type or search type is a 400 naming the param; a place, a
genre or a country that does not exist on the site is a 404 (api.py looks
them up in the site's own lists).
"""
from datetime import date

from marshmallow import ValidationError, fields, pre_load, validate, validates_schema

from resident_advisor import refs
from schema_fields import BaseSchema as _SharedBaseSchema
from schema_fields import ChoiceField, CommaListField, DateField, Flag, PageField, QueryField, RefField, StrippedString
from scraper_utils.schema import max_length as _max_length

MAX_SEARCH_PAGE = 100       # the site serves 10,000 rows of a search: page 100 of 100 has rows, page 101 is empty (2026-12-03)
MAX_LIST_PAGE = 100         # the same depth for a venue's, an artist's or a promoter's events
FIRST_YEAR = 1990           # the site's oldest listings are of the 1990s
DEFAULT_RADIUS_KM = 10
MAX_RADIUS_KM = 500


class BaseSchema(_SharedBaseSchema):
    """The base of every /resident-advisor/* schema."""

    @pre_load
    def empty_is_absent(self, data, **kwargs):
        """An optional param sent empty (`page=`: a form or an automation
        that sends every field) is the absent param, so it takes its
        default. A required param sent empty is still refused."""
        required = {field.data_key or name for name, field in self.fields.items() if field.required}
        return {key: value for key, value in data.items()
                if key in required or not (isinstance(value, str) and not value.strip())}


class EventRefField(RefField):
    resolver = staticmethod(refs.resolve_event)


class EventsRefField(RefField):
    """'2570959, <link>, ...' -> the event ids, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_events)


class VenueRefField(RefField):
    resolver = staticmethod(refs.resolve_venue)


class ArtistRefField(RefField):
    """-> {"slug"} | {"id"}"""
    resolver = staticmethod(refs.resolve_artist)


class PromoterRefField(RefField):
    resolver = staticmethod(refs.resolve_promoter)


class LabelRefField(RefField):
    resolver = staticmethod(refs.resolve_label)


class LocationField(RefField):
    """-> {"area_id"} | {"country", "area"} | {"country"} | {"name"}"""
    resolver = staticmethod(refs.resolve_location)


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


def _today():
    return date.today().isoformat()


def _text(description, maximum):
    return StrippedString(load_default=None, validate=_max_length(maximum), metadata={"description": description})


def _year():
    return fields.Integer(
        strict=False, load_default=None,
        validate=validate.Range(min=FIRST_YEAR, max=date.today().year + 3),
        metadata={"description": "only the events of this year (2019). With no period given, the whole year is listed"})


_LOCATION_HELP = ("an area id (34), a place (de/berlin, berlin), a country (de, germany) or a ra.co events link; "
                  "locations/search and locations/list give the values")


# ---- events --------------------------------------------------------------------------

class EventsSearchSchema(BaseSchema):
    location = LocationField(required=False, load_default=None, metadata={
        "description": _LOCATION_HELP + ". Left out: events worldwide"})
    query = _text("words to find in the event titles (klubnacht)", 100)
    date_from = DateField(load_default=_today, metadata={
        "description": "first day to list, YYYY-MM-DD (default today; a past day lists past events)"})
    date_to = DateField(metadata={"description": "last day to list, YYYY-MM-DD"})
    genre = _text("a genre's slug or name from genres/list (techno, Drum & Bass)", 60)
    event_type = ChoiceField(list(refs.EVENT_TYPES), metadata={
        "description": "club_night, festival or day_party"})
    picks_only = Flag(load_default=False, metadata={"description": "true: only the events the site's editors picked (RA Picks)"})
    latitude = fields.Float(load_default=None, validate=validate.Range(min=-90, max=90), metadata={
        "description": "with longitude: only events within radius_km of this point"})
    longitude = fields.Float(load_default=None, validate=validate.Range(min=-180, max=180), metadata={
        "description": "with latitude: only events within radius_km of this point"})
    radius_km = fields.Float(load_default=None, validate=validate.Range(min=1, max=MAX_RADIUS_KM), metadata={
        "description": f"the distance from latitude / longitude in km (1 to {MAX_RADIUS_KM}, default {DEFAULT_RADIUS_KM})"})
    sort = DefaultedChoice(list(refs.EVENT_SORTS), load_default="date", metadata={
        "description": "date (default: by day, the most popular of a day first), date_desc, popular, newest "
                       "(the latest posted first) or title"})
    page = PageField(max_page=MAX_SEARCH_PAGE, metadata={"description": "page number, 100 events a page (1 to 100)"})

    @validates_schema
    def _check(self, data, **kwargs):
        if data.get("date_to") and data.get("date_from") and data["date_to"] < data["date_from"]:
            raise ValidationError("Must not be before date_from.", "date_to")
        has_latitude, has_longitude = data.get("latitude") is not None, data.get("longitude") is not None
        if has_latitude != has_longitude:
            raise ValidationError("latitude and longitude go together.", "longitude" if has_latitude else "latitude")
        if data.get("radius_km") is not None and not has_latitude:
            raise ValidationError("Needs latitude and longitude.", "radius_km")


class EventSchema(BaseSchema):
    event = EventRefField(metadata={"description": "an event id (2570959) or a ra.co event link"})


class EventsBulkSchema(BaseSchema):
    events = EventsRefField(metadata={
        "description": f"up to {refs.MAX_BULK_EVENTS} event ids or ra.co event links, comma-separated"})


# ---- the events of a venue, an artist, a promoter ------------------------------------

class _ProfileEventsSchema(BaseSchema):
    period = ChoiceField(list(refs.PERIODS), metadata={
        "description": "upcoming (default), past or all. With a year and no period: all of that year"})
    year = _year()
    sort = ChoiceField(list(refs.PROFILE_EVENT_SORTS), metadata={
        "description": "date (the earliest first), date_desc (the latest first) or popular. "
                       "Default: date for upcoming and all, date_desc for past"})
    page = PageField(max_page=MAX_LIST_PAGE, metadata={"description": "page number, 100 events a page"})


class VenuesEventsSchema(_ProfileEventsSchema):
    venue = VenueRefField(metadata={"description": "a venue id (5031) or a ra.co venue link"})


class ArtistsEventsSchema(_ProfileEventsSchema):
    artist = ArtistRefField(metadata={"description": "an artist's slug (benklock), id (966) or ra.co link"})
    country = _text("only the artist's events in this country: a country code (us) or name (germany)", 60)


class PromotersEventsSchema(_ProfileEventsSchema):
    promoter = PromoterRefField(metadata={"description": "a promoter id (8711) or a ra.co promoter link"})


# ---- profiles ------------------------------------------------------------------------

class VenueSchema(BaseSchema):
    venue = VenueRefField(metadata={"description": "a venue id (5031) or a ra.co venue link"})


class ArtistSchema(BaseSchema):
    artist = ArtistRefField(metadata={"description": "an artist's slug (benklock), id (966) or ra.co link"})


class PromoterSchema(BaseSchema):
    promoter = PromoterRefField(metadata={"description": "a promoter id (8711) or a ra.co promoter link"})


class LabelSchema(BaseSchema):
    label = LabelRefField(metadata={"description": "a label id (1) or a ra.co label link"})


# ---- the lists of an area ------------------------------------------------------------

class VenuesListSchema(BaseSchema):
    location = LocationField(metadata={
        "description": "the area to list: an area id (34), a place (de/berlin, berlin) or a ra.co link that names it"})
    sort = DefaultedChoice(list(refs.LIST_SORTS), load_default="alphabetical", metadata={
        "description": f"alphabetical (default: every venue of the area) or popular (the site's top {refs.POPULAR_LIMIT})"})
    include_closed = Flag(load_default=False, metadata={
        "description": "true: also the venues that have closed (alphabetical only)"})

    @validates_schema
    def _check(self, data, **kwargs):
        if data.get("include_closed") and data.get("sort") == "popular":
            raise ValidationError("The popular list has open venues only; use sort=alphabetical.", "include_closed")


class PromotersListSchema(BaseSchema):
    location = LocationField(metadata={
        "description": "the area to list: an area id (34), a place (de/berlin, berlin) or a ra.co link that names it"})
    sort = DefaultedChoice(list(refs.LIST_SORTS), load_default="alphabetical", metadata={
        "description": f"alphabetical (default: every promoter of the area) or popular (the site's top {refs.POPULAR_LIMIT})"})


# ---- search and the reference lists --------------------------------------------------

class SearchAllSchema(BaseSchema):
    query = QueryField(max_length=100, metadata={"description": "what to look for (berghain)"})
    types = CommaListField(allowed=list(refs.SEARCH_TYPES), upper=False, max_items=len(refs.SEARCH_TYPES), metadata={
        "description": "which kinds to search, comma-separated: artist, venue, promoter, label, event, location "
                       "(default: all of them)"})


class LocationsSearchSchema(BaseSchema):
    query = QueryField(max_length=60, metadata={"description": "the start of a city, region or country name (lon)"})


class LocationsListSchema(BaseSchema):
    pass


class GenresListSchema(BaseSchema):
    pass
