# 🚀 Resident Advisor Scraper

Resident Advisor Scraper is a **free and open-source** scraper that gets you **unlimited** detailed Resident Advisor data for free.

## ✨ What Can I Get?

- 🎟️ **21,000+ upcoming events in 108 countries** — full lineups with set times, ticket tiers with prices and sold-out status, venue, promoters, genres and flyers
- 🏛️ **135,000+ clubs and venues in 147 countries** — address, coordinates, capacity, website, phone, followers and the artists who play there most
- 🎧 **DJ profiles with gig histories back to 1999** — bio, booking contact, socials, labels, related artists and the clubs and cities they play most
- 📣 **Every promoter and club of a city in one call** — 3,409 promoters and 2,622 venues in New York City alone, plus record labels with every artist and RA review

## 🎟️ Example: A Full Resident Advisor Event

```json
{
  "id": "2573660",
  "title": "9th Anniversary Nonstop: Aurora Halal b2b OK Williams, DJ TOOL, Paula Tape, Sedef Adasï",
  "link": "https://ra.co/events/2573660",
  "start_time": "2026-12-05T22:00:00",
  "end_time": "2026-12-06T22:00:00",
  "timezone": "America/New_York",
  "is_pick": true,
  "cost": "$30+",
  "minimum_age": 21,
  "lineup": "22:00 - 01:00 Yibing\n01:00 - 03:30 Paula Tape\n03:30 - 06:00 Eamon Harkin\n06:00 - 09:00 Matas…",
  "artists": [
    { "name": "Aurora Halal", "link": "https://ra.co/dj/aurorahalal", "follower_count": 7059 },
    { "name": "Paula Tape", "link": "https://ra.co/dj/Paulatape", "follower_count": 3308 }
  ],
  "genres": [{ "name": "Techno", "slug": "techno" }, { "name": "House", "slug": "house" }],
  "venue": { "name": "Nowadays", "address": "56-06 Cooper Ave. Ridgewood, NY 11385 USA", "coordinates": { "latitude": 40.692462, "longitude": -73.901536 } },
  "area": { "name": "New York City", "slug": "us/newyorkcity" },
  "promoters": [{ "id": "75430", "name": "Nowadays", "follower_count": 2502 }],
  "interested_count": 1821,
  "pick": { "text": "No bedtime for the ninth birthday. Paula Tape's acid house warps the small hours…" },
  "ticketing": {
    "currency": "USD",
    "is_available": true,
    "tickets": [
      { "title": "Dec 5 / Sat Night 10PM - 5AM First Release", "status": "sold_out", "price": 37.65 },
      { "title": "Dec 6 / Early Sun 5AM - 10AM First Release", "status": "available", "price": 32.3 }
    ]
  }
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free Resident Advisor Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/resident-advisor-scraper
cd resident-advisor-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

Resident Advisor answers your own connection, so no proxy is needed: every request is plain HTTP, with no browser to run. Want to go through a proxy anyway? Set `RESIDENT_ADVISOR_PROXY=http://user:pass@host:port`.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/events/details?event=2573660"
```

```json
{
  "id": "2573660",
  "title": "9th Anniversary Nonstop: Aurora Halal b2b OK Williams, DJ TOOL, Paula Tape, Sedef Adasï",
  "link": "https://ra.co/events/2573660",
  "date": "2026-12-05",
  "start_time": "2026-12-05T22:00:00",
  "end_time": "2026-12-06T22:00:00",
  "is_pick": true,
  "cost": "$30+",
  "minimum_age": 21,
  "venue": { "id": "105873", "name": "Nowadays", "address": "56-06 Cooper Ave. Ridgewood, NY 11385 USA" },
  "area": { "name": "New York City", "slug": "us/newyorkcity", "timezone": "America/New_York" },
  "interested_count": 1821,
  "ticketing": {
    "currency": "USD",
    "count": 9,
    "tickets": [
      { "title": "Dec 5 / Sat Night 10PM - 5AM Final Release", "status": "available", "price": 43.05 }
    ]
  }
}
```

All 16 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

16 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Event Details | `/events/details` | A full event: lineup, ticket prices, venue and promoters |
| Search All | `/search/all` | Artists, clubs, promoters, labels, events and places by name |
| Search Events | `/events/search` | Events by city, dates, genre or type, 100 per page |
| Bulk Events | `/events/bulk` | Up to 100 full events in one call |
| Venue Details / Events | `/venues/details`, `/venues/events` | A club's profile and every event it ever listed (website contacts: hosted API only) |
| Venues | `/venues/list` | Every club of a city, or its 20 most popular (website contacts: hosted API only) |
| Artist Details / Events | `/artists/details`, `/artists/events` | A DJ's profile, booking contact and whole gig history (website contacts: hosted API only) |
| Promoter Details / Events | `/promoters/details`, `/promoters/events` | A promoter's profile and every event it ran (website contacts: hosted API only) |
| Promoters | `/promoters/list` | Every promoter of a city, or its 20 most popular (website contacts: hosted API only) |
| Label Details | `/labels/details` | A record label with every artist and RA review (website contacts: hosted API only) |
| Locations | `/locations/search`, `/locations/list` | Every country, city and region with the slug filters take |
| Genres | `/genres/list` | Every genre with the slug the genre filter takes |

## 🔍 Exploring Parameters

The same API is published on RapidAPI, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Subscribe to the free plan](https://rapidapi.com/OmkarCloud/api/best-resident-advisor-scraper-free-1000-calls/pricing) — 1,000 calls/month, no credit card.
2. [Try the endpoints in the playground](https://rapidapi.com/OmkarCloud/api/best-resident-advisor-scraper-free-1000-calls/playground) — every param is pre-filled, so you see real data in one click.
3. Copy the generated code and replace `https://best-resident-advisor-scraper-free-1000-calls.p.rapidapi.com` with `http://localhost:8000`. It will now run against your local API.

```python
import requests

# generated by the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/events/details",
    params={"event": "2573660"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about Resident Advisor Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/resident-advisor-scraper-github-whatsapp)

[![Ask Us by Email about Resident Advisor Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20Resident%20Advisor%20Scraper%20API&body=I%20need%20help%20using%20the%20Resident%20Advisor%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/resident-advisor-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/resident-advisor-scraper)
