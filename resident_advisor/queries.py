"""The GraphQL documents /resident-advisor/* sends to ra.co/graphql.

The site's pages ask for the handful of fields each one draws; a GraphQL
selection returns nothing it was not asked for, so these documents name
every field of a record a signed-out visitor may read (the site's schema is
open to introspection; each field was sent alone on 2026-12-04 and the ones
that answer "not authorized" for a visitor were left out). The operation
names are the site's own for the page each document replaces.

Fields left out on purpose:
  * visitor state (isFollowing, isSaved, isInterested, userOrders, ...)
  * what answers "not authorized" without a login (ticket allocations,
    revenue, the guest list, a promoter's VAT number, ...)
  * Event.viewCount: the site answers "Cannot return null for non-nullable
    field" and with it nulls the whole event
  * Event.admin.name and Promoter.user: the pages show an event admin's
    username only, and no account behind a promoter
  * what is the same for every record a visitor can read (status LIVE,
    visibility PUBLIC, approvalStatus APPROVED, live true, a ticket's
    `visible`) and the site's own bookkeeping (submissionSource,
    hideFromListings, embargoDate, listingItemId, index, an image's crop,
    a ticket tier's name type, the basket flow)
  * Event.attending (the same number as interestedCount) and
    Event.country (the same as area.country)
  * the bare file names next to a full image link (Promoter.logoLarge,
    Promoter.imageFeature, Label.imageLarge)
  * the site's editorial (news, reviews, features, podcasts) of a venue,
    an artist or a promoter; a label's reviews are its releases and stay
"""

_COUNTRY = "id name urlCode isoCode"

_AREA = "id name urlName parentId isCountry ianaTimeZone country { %s }" % _COUNTRY

# The venue inside an event: where it is. venues/details has the rest.
_VENUE_IN_EVENT = "id name address contentUrl tba isClosed capacity location { latitude longitude }"

_TICKET_TIER = """
fragment ticketTier on Ticketing_TicketTierV2 {
  id
  title
  description
  displayStatus
  createdAt
  updatedAt
  saleStatus { name hidden soldOut }
  ticketSalesPeriod { startDate endDate }
  ticketCost(promoCodes: $promoCodes) { displayPrice displayFee displayPromoPrice displayPromoFee type }
  availableOrderQuantity { maxPerTier minPerTier }
  currency { code }
}

fragment ticketGroup on Ticketing_TicketGroup {
  id
  name
  description
  ticketTiers(promoCodes: $promoCodes) { ...ticketTier }
  ticketCategory { name }
  ticketSubCategory { name }
  image { imageUrl }
}
"""

# Every public field of an event. `tickets` is the site's older ticket
# list (ticketingSystem LEGACY), `ticketing` the newer one (ENTIRE): an
# event has rows in one of the two.
EVENT_FRAGMENT = """
fragment eventRecord on Event {
  id
  title
  contentUrl
  date
  startTime
  endTime
  time
  isFestival
  isMultiDayEvent
  isTicketed
  hasSecretVenue
  secretVenueReveal { revealDate message }
  cost
  minimumAge
  content
  lineup
  interestedCount
  flyerFront
  flyerBack
  datePosted
  dateCreated
  dateUpdated
  images { id filename alt type }
  area { %(area)s }
  venue { %(venue)s }
  promoters { id name contentUrl isFestival logoUrl followerCount }
  artists { id name contentUrl urlSafeName image followerCount country { %(country)s } }
  genres { id name slug contentUrl }
  pick { id blurb author { id name username contributor } }
  promotionalLinks { title url }
  playerLinks { id sourceId audioService { id name } }
  setTimes { lineup status }
  childEvents { id title date startTime endTime contentUrl isTicketed }
  admin { id username }
  ticketingSystem
  resaleActive
  presaleStatus
  tickets(queryType: AVAILABLE) {
    id
    title
    validType
    onSaleFrom
    onSaleUntil
    priceRetail
    bookingFee
    isAddOn
    dateCreated
    currency { code }
  }
  ticketing {
    isAnyTicketTierAvailable(promoCodes: $promoCodes)
    currency { code }
    ticketListingItems(promoCodes: $promoCodes) {
      __typename
      ... on Ticketing_TicketTierV2 { ...ticketTier }
      ... on Ticketing_TicketGroup { ...ticketGroup }
      ... on Ticketing_TicketStep {
        id
        name
        description
        ticketGroups(promoCodes: $promoCodes) { ...ticketGroup }
      }
    }
  }
}
%(tiers)s""" % {"area": _AREA, "country": _COUNTRY, "venue": _VENUE_IN_EVENT, "tiers": _TICKET_TIER}

EVENT_DETAIL = """
query GET_EVENT_DETAIL($id: ID!, $promoCodes: [String!]) {
  event(id: $id) { ...eventRecord }
}
""" + EVENT_FRAGMENT

EVENTS_BY_IDS = """
query GET_EVENT_DETAIL($ids: [ID], $promoCodes: [String!]) {
  events(type: BYIDS, ids: $ids) { ...eventRecord }
}
""" + EVENT_FRAGMENT

# The events page's own search. A row is one day of an event (an event of
# several days has one row a day). The page asks for a card's worth of each
# event; this asks for the whole record, so a page of the search needs no
# second call (100 full records answer in about 3 s, 2026-12-04).
EVENT_LISTINGS = """
query GET_EVENT_LISTINGS($filters: FilterInputDtoInput, $filterOptions: FilterOptionsInputDtoInput, $page: Int, $pageSize: Int, $sort: SortInputDtoInput, $promoCodes: [String!]) {
  eventListings(filters: $filters, filterOptions: $filterOptions, pageSize: $pageSize, page: $page, sort: $sort) {
    data {
      id
      listingDate
      event { ...eventRecord }
    }
    filterOptions {
      genre { label value count }
      eventType { value count }
    }
    totalResults
  }
}
""" + EVENT_FRAGMENT

# The event list of a venue, an artist or a promoter (the site's older
# listing call: it is the one that takes those three as filters), again
# with the whole record in each row.
PROFILE_EVENTS = """
query GET_DEFAULT_EVENTS_LISTING($indices: [IndexType!], $aggregations: [ListingAggregationType!], $filters: [FilterInput], $pageSize: Int, $page: Int, $sortField: FilterSortFieldType, $sortOrder: FilterSortOrderType, $promoCodes: [String!]) {
  listing(indices: $indices, aggregations: $aggregations, filters: $filters, pageSize: $pageSize, page: $page, sortField: $sortField, sortOrder: $sortOrder) {
    data {
      ... on Event { ...eventRecord }
    }
    totalResults
    aggregations {
      type
      values { value name }
    }
  }
}
""" + EVENT_FRAGMENT

VENUE = """
query GET_VENUE($id: ID!) {
  venue(id: $id) {
    id
    name
    contentUrl
    isClosed
    tba
    raSays
    address
    phone
    website
    capacity
    blurb
    logoUrl
    photo
    followerCount
    eventCountThisYear
    location { latitude longitude }
    area { %(area)s }
    topArtists { id name contentUrl urlSafeName image followerCount }
  }
}
""" % {"area": _AREA, "country": _COUNTRY}

VENUES = """
query GET_ALL_VENUES($areaId: ID, $orderBy: OrderByType!, $limit: Int, $closed: Boolean) {
  venues(areaId: $areaId, orderBy: $orderBy, limit: $limit, closed: $closed) {
    id
    name
    contentUrl
    address
    website
    phone
    isClosed
    capacity
    logoUrl
    followerCount
    eventCountThisYear
    location { latitude longitude }
  }
}
"""

ARTIST = """
query GET_ARTIST_BY_SLUG($slug: String, $id: ID) {
  artist(slug: $slug, id: $id) {
    id
    name
    urlSafeName
    contentUrl
    status
    firstName
    lastName
    aliases
    pronouns
    image
    coverImage
    followerCount
    upcomingEventsCount
    bookingDetails
    website
    facebook
    instagram
    twitter
    soundcloud
    bandcamp
    discogs
    area { %(area)s }
    country { %(country)s }
    residentCountry { %(country)s }
    biography { blurb content }
    firstEvent { id title date contentUrl venue { id name contentUrl } area { id name urlName country { %(country)s } } }
    venuesMostPlayed(limit: 20) { id name contentUrl area { id name urlName country { %(country)s } } }
    regionsMostPlayed(limit: 20) { id name urlName country { %(country)s } }
    relatedArtists(limit: 50) { id name contentUrl urlSafeName image followerCount }
    labels(limit: 100) { id name contentUrl imageUrl followerCount }
  }
}
""" % {"area": _AREA, "country": _COUNTRY}

PROMOTER = """
query GET_PROMOTER_DETAIL($id: ID!) {
  promoter(id: $id) {
    id
    name
    contentUrl
    isFestival
    hasTicketAccess
    venueId
    blurb
    website
    email
    facebook
    instagram
    twitter
    youtube
    socialMediaLinks { id platform link }
    logoUrl
    coverUrl
    followerCount
    upcomingEventsCount
    area { %(area)s }
  }
}
""" % {"area": _AREA}

PROMOTERS = """
query GET_ALL_PROMOTERS($areaId: ID, $orderBy: OrderByType, $limit: Int) {
  promoters(areaId: $areaId, orderBy: $orderBy, limit: $limit) {
    id
    name
    contentUrl
    isFestival
    logoUrl
    website
    followerCount
    upcomingEventsCount
  }
}
"""

LABEL = """
query GET_LABEL($id: ID!) {
  label(id: $id) {
    id
    name
    contentUrl
    blurb
    dateEstablished
    imageUrl
    link
    facebook
    twitter
    soundcloud
    discogs
    followerCount
    area { %(area)s }
    artists(limit: 500) { id name contentUrl urlSafeName image followerCount }
    reviews(limit: 500) { id title date blurb contentUrl imageUrl recommended type label releaseDate catalogue }
  }
}
""" % {"area": _AREA}

SEARCH = """
query GET_GLOBAL_SEARCH_RESULTS($searchTerm: String!, $indices: [IndexType!], $limit: Int) {
  search(searchTerm: $searchTerm, limit: $limit, indices: $indices, includeNonLive: false) {
    searchType
    id
    value
    areaName
    countryName
    countryCode
    contentUrl
    imageUrl
    score
    clubName
    clubContentUrl
    date
  }
}
"""

# Every country with its areas. The list of a country is flat: a sub-area
# (Munich) stands beside its parent (Bavaria) and names it in parentId.
# This is the tree a `location` is resolved in.
LOCATIONS = """
query GET_ALL_LOCATIONS_QUERY {
  countries {
    id
    name
    urlCode
    isoCode
    topCountry
    ticketsEnabled
    currency { code symbol }
    areas { ...areaRow }
  }
}

fragment areaRow on Area {
  id
  name
  urlName
  parentId
  isCountry
  ianaTimeZone
  population
  eventsCount
  venuesCount
  location { latitude longitude }
}
"""

# Who a venue, an artist or a promoter is: what their event lists are
# headed with, and how an unknown one is told from one with no events (the
# list call answers no rows for both).
VENUE_NAME = """
query GET_VENUE($id: ID!) {
  venue(id: $id) { id name contentUrl }
}
"""

ARTIST_NAME = """
query GET_ARTIST_BY_SLUG($slug: String, $id: ID) {
  artist(slug: $slug, id: $id) { id name urlSafeName contentUrl }
}
"""

PROMOTER_NAME = """
query GET_PROMOTER_DETAIL($id: ID!) {
  promoter(id: $id) { id name contentUrl }
}
"""

GENRES = """
query GET_GENRES {
  genres {
    id
    name
    slug
    contentUrl
  }
}
"""
