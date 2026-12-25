from __future__ import annotations

import json
import os
from dataclasses import replace
from tempfile import NamedTemporaryFile
from typing import Dict
from urllib.parse import urlsplit

from .model import Listing, Observation, build_property_key, is_same_listing


def load_listings(path: str) -> Dict[str, Listing]:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {key: Listing.from_dict(item) for key, item in data.items()}


def _atomic_write(path: str, data: str) -> None:
    dirpath = os.path.dirname(path) or "."
    with NamedTemporaryFile("w", delete=False, dir=dirpath, encoding="utf-8") as tf:
        tf.write(data)
        tempname = tf.name
    os.replace(tempname, path)


def save_listings(listings: Dict[str, Listing], path: str) -> None:
    serializable = {key: listing.to_dict() for key, listing in listings.items()}
    _atomic_write(path, json.dumps(serializable, ensure_ascii=False, indent=2))


def _matches_observation(obs: Observation, observation: Observation) -> bool:
    return (
        obs.price == observation.price
        and obs.source == observation.source
        and obs.observed_at.date() == observation.observed_at.date()
    )


def _sort_and_label(observations: list[Observation]) -> None:
    """Order the history by email date, since an email can be processed late, and set each kind."""
    observations.sort(key=lambda obs: obs.observed_at)
    last_price = None
    for index, obs in enumerate(observations):
        if any(_matches_observation(earlier, obs) for earlier in observations[:index]):
            obs.kind = "duplicate"
        elif index == 0:
            obs.kind = "new"
        elif None not in (obs.price, last_price) and obs.price != last_price:
            obs.kind = "price_change"
        else:
            obs.kind = "active"
        if obs.price is not None:
            last_price = obs.price


def upsert(listings: Dict[str, Listing], new_listing: Listing, observation: Observation) -> None:
    key = new_listing.property_key or build_property_key(new_listing)
    new_listing.property_key = key
    existing = listings.get(key) or next(
        (listing for listing in listings.values() if is_same_listing(listing, new_listing)), None
    )
    seen_at = observation.observed_at

    if existing is None:
        new_listing.first_seen = seen_at
        new_listing.last_seen = seen_at
        new_listing.observations.append(replace(observation, kind="new"))
        listings[key] = new_listing
        return

    existing.first_seen = min(existing.first_seen, seen_at)
    existing.last_seen = max(existing.last_seen, seen_at)
    existing.is_active = True

    if new_listing.url and urlsplit(new_listing.url).path not in ('', '/'):
        existing_url_path = urlsplit(existing.url or '').path
        if existing_url_path in ('', '/'):
            existing.url = new_listing.url

    if new_listing.address and not existing.address:
        existing.address = new_listing.address
    if new_listing.title and not existing.title:
        existing.title = new_listing.title
    if new_listing.rooms is not None and existing.rooms is None:
        existing.rooms = new_listing.rooms
    if new_listing.surface_m2 is not None and existing.surface_m2 is None:
        existing.surface_m2 = new_listing.surface_m2
    if new_listing.commune and not existing.commune:
        existing.commune = new_listing.commune
    if new_listing.canton and not existing.canton:
        existing.canton = new_listing.canton
    if new_listing.npa is not None and existing.npa is None:
        existing.npa = new_listing.npa

    # Record a repeated alert at most once.
    if sum(_matches_observation(obs, observation) for obs in existing.observations) < 2:
        existing.observations.append(replace(observation))
    _sort_and_label(existing.observations)
