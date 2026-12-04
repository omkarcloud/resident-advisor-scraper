"""Offline tests for what only the hosted service adds to /resident-advisor/*:
the website contacts option (website_contacts_crawl_mode) of the four
profiles and the two lists of an area, the route block in routes.py and the
exit config. The option belongs to the hosted service (contact_client.py and
the contact scraper); where that module is absent, this file is skipped.

    python -m pytest resident_advisor/test_website_contacts.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

cc = pytest.importorskip("contact_client", reason="website contacts are an option of the hosted service")

import cache  # noqa: E402
import config  # noqa: E402
from resident_advisor import api, cache_config, fetch, schemas  # noqa: E402
from resident_advisor.test_api import Site, fixture  # noqa: E402


@pytest.fixture
def site(monkeypatch):
    return Site(monkeypatch)


def test_the_exit_is_the_configured_one():
    assert config.RESIDENT_ADVISOR_EXIT == "direct"
    assert "resident-advisor" in config.POOLLESS_FLAGS


# ---- the four profiles and their website contacts -------------------------------------

@pytest.fixture
def crawls(monkeypatch):
    """Replaces the crawl: records (website, mode) and answers a small result."""
    monkeypatch.setattr(cache, "storage", lambda: None)
    seen = []

    def crawl(website, mode="key_pages"):
        seen.append((website, mode))
        return {"domain": website.split("//")[-1].strip("/"), "emails": [{"value": "hi@example.com"}]}

    monkeypatch.setattr(cc, "get_website_contacts", crawl)
    return seen


PROFILES = [
    # endpoint, schema, param, value, cache ttl, the key website_contacts follows
    ("venues_details", schemas.VenueSchema, "venue", "5031", cache_config.VENUE_CACHE, ("phone",)),
    ("artists_details", schemas.ArtistSchema, "artist", "benklock", cache_config.ARTIST_CACHE, ("social",)),
    ("promoters_details", schemas.PromoterSchema, "promoter", "8711", cache_config.PROMOTER_CACHE, ("social",)),
    ("labels_details", schemas.LabelSchema, "label", "1", cache_config.LABEL_CACHE, ("social",)),
]


@pytest.mark.parametrize("name, schema, param, value, ttl, after", PROFILES)
def test_a_profile_takes_website_contacts_crawl_mode(site, crawls, name, schema, param, value, ttl, after):
    route_schema = cc.with_crawl_mode(schema)
    impl = cc.with_website_contacts(getattr(api, name), "resident-advisor", ttl, after=after)
    off = impl(**route_schema().load({param: value}))
    assert route_schema().load({param: value})["website_contacts_crawl_mode"] == "off"
    assert "website_contacts" not in off and crawls == []
    assert off["website"], f"the {name} fixture has no website"
    out = impl(**route_schema().load({param: value, "website_contacts_crawl_mode": "homepage"}))
    assert crawls == [(off["website"], "homepage")]
    keys = list(out)
    assert keys[keys.index("website_contacts") - 1] == after[0]
    assert out["website_contacts"]["emails"] == [{"value": "hi@example.com"}]
    assert {key: item for key, item in out.items() if key != "website_contacts"} == off
    assert "website_contacts_crawl_mode" not in schema().fields


LISTS = [
    # endpoint, schema, the rows, the key website_contacts follows
    ("venues_list", schemas.VenuesListSchema, "venues", ("phone",)),
    ("promoters_list", schemas.PromotersListSchema, "promoters", ()),
]


@pytest.mark.parametrize("name, schema, rows_key, after", LISTS)
def test_a_list_of_an_area_takes_website_contacts_crawl_mode(site, crawls, name, schema, rows_key, after):
    route_schema = cc.with_crawl_mode(schema)
    impl = cc.with_website_contacts(getattr(api, name), "resident-advisor", cache_config.LIST_CACHE,
                                    items_key=rows_key, after=after)
    off = impl(**route_schema().load({"location": "de/berlin", "sort": "popular"}))
    assert crawls == [] and all("website_contacts" not in row for row in off[rows_key])
    with_site = [row["website"] for row in off[rows_key] if row["website"]]
    assert with_site, f"no row of the {name} fixture has a website"
    out = impl(**route_schema().load({"location": "de/berlin", "sort": "popular", "website_contacts_crawl_mode": "homepage"}))
    assert sorted(crawls) == sorted((website, "homepage") for website in set(with_site))      # one crawl per website
    assert [row["id"] for row in out[rows_key]] == [row["id"] for row in off[rows_key]]
    for row in out[rows_key]:
        keys = list(row)
        assert keys[keys.index("website_contacts") - 1] == (after[0] if after else "website")
        assert (row["website_contacts"] is None) == (row["website"] is None)
    assert {key: value for key, value in out.items() if key != rows_key} == {
        key: value for key, value in off.items() if key != rows_key}


def test_a_profile_without_a_website_answers_null_contacts(site, crawls, monkeypatch):
    record = dict(fixture("venue")["data"]["venue"], website=None)
    monkeypatch.setattr(fetch, "fetch_venue", lambda venue_id: record)
    impl = cc.with_website_contacts(api.venues_details, "resident-advisor", cache_config.VENUE_CACHE, after=("phone",))
    out = impl(venue="5031", website_contacts_crawl_mode="deep")
    assert out["website"] is None and out["website_contacts"] is None and crawls == []


def test_a_profile_is_cached_once_whatever_the_crawl_mode(site, crawls, monkeypatch):
    calls = []

    def cached_call(namespace, data, fn, ttl, **kwargs):
        calls.append((namespace, dict(data), ttl))
        return fn(**data)

    monkeypatch.setattr(cache, "cached_call", cached_call)
    impl = cc.with_website_contacts(api.venues_details, "resident-advisor", cache_config.VENUE_CACHE, after=("phone",))
    impl(venue="5031", website_contacts_crawl_mode="off")
    impl(venue="5031", website_contacts_crawl_mode="homepage")
    assert calls == [("resident-advisor.venues_details", {"venue": "5031"}, cache_config.VENUE_CACHE)] * 2


def test_the_routes_register_under_the_flag():
    routes_py = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "routes.py"),
                     encoding="utf-8").read()
    block = routes_py.split('if "resident-advisor" in _ACTIVE:', 1)[1].split("\nif ", 1)[0]
    paths = [line.split('"')[1] for line in block.splitlines() if line.strip().startswith('_ra_route("')]
    assert paths == ["/resident-advisor/" + path for path in (
        "events/search", "events/details", "events/bulk", "venues/details", "venues/events", "venues/list",
        "artists/details", "artists/events", "promoters/details", "promoters/events", "promoters/list",
        "labels/details", "search/all", "locations/search", "locations/list", "genres/list")]
    code = "\n".join(line for line in block.splitlines() if not line.strip().startswith("#"))
    assert "cache=" not in code                              # the profile routes cache inside with_website_contacts
    assert code.count("paginated=True") == 4
    # the four profiles and the two lists of an area carry a website
    assert code.count("with_crawl_mode(") == 6 and code.count("with_website_contacts(") == 6
    assert 'items_key="venues"' in code and 'items_key="promoters"' in code
