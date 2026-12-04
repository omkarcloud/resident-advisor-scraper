"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from resident_advisor import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # One event in full: lineup, artists, ticket tiers with prices, venue, promoters, genres and times.
    save("events_details.json", run(schemas.EventSchema, api.events_details, event='2573660'))

    # Artists, clubs, promoters, labels, events and places whose name matches, with their ids and links.
    save("search_all.json", run(schemas.SearchAllSchema, api.search_all, query='boiler room'))

    # New York City's upcoming events, 100 full records a page (leave location out for the whole world).
    save("events_search.json", run(schemas.EventsSearchSchema, api.events_search, location='us/newyorkcity'))
