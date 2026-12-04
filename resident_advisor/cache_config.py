"""Cache TTL per /resident-advisor/* surface (cache.py, keyed on the
validated params).
"""
from datetime import timedelta

# events/search: new events are posted all day and the interest counts and
# ticket states of a row move; a search page is also the heaviest answer
SEARCH_CACHE = timedelta(minutes=30)
# events/details, events/bulk: ticket tiers sell out and prices step up
# within the hour before a night
EVENT_CACHE = timedelta(minutes=30)
# venues/events, artists/events, promoters/events: the same event rows,
# for one profile; a past list changes only when the profile plays again
PROFILE_EVENTS_CACHE = timedelta(hours=1)
# who a venue, an artist or a promoter is (the head of their event list
# and the artist's id behind a slug): names and ids do not move
PROFILE_NAME_CACHE = timedelta(days=7)
# venues/details: the profile is edited rarely; the follower count and the
# year's event count move by a few a day
VENUE_CACHE = timedelta(hours=12)
# artists/details: the same, plus the upcoming-events count
ARTIST_CACHE = timedelta(hours=12)
# promoters/details: the same
PROMOTER_CACHE = timedelta(hours=12)
# labels/details: a label gains an artist or a review a few times a year
LABEL_CACHE = timedelta(hours=24)
# venues/list, promoters/list: an area gains a venue or a promoter every
# few days; the whole list of a city is the slowest call (up to 6 s)
LIST_CACHE = timedelta(hours=12)
# search/all, locations/search: new profiles and events reach the search
# within the day
SITE_SEARCH_CACHE = timedelta(hours=3)
# locations/list: the tree of countries and areas changes a few times a
# year; the event and venue counts in it move daily
LOCATIONS_CACHE = timedelta(hours=24)
# genres/list: the site's 70 genres, a fixed list
GENRES_CACHE = timedelta(days=7)

# How long a pod keeps its own copy of the locations tree and the genre
# list (what `location` and `genre` are resolved in), in seconds.
MEMO_SECONDS = 6 * 3600
