import json
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from pathlib import Path

import pytest

import housing_monitor.pipeline as pipeline
from housing_monitor.email_ingestion.model import Listing, Observation, extract_commune
from housing_monitor.email_ingestion.storage import upsert

TRAINING_SET = Path(__file__).parents[1] / 'data' / 'email_training_set'
NOW = datetime(2026, 10, 20, tzinfo=timezone.utc)
EXPECTED_LISTINGS = [
    listing
    for path in sorted(TRAINING_SET.glob('*/*.expected.json'))
    for listing in json.loads(path.read_text(encoding='utf-8'))
]


def key(**changes):
    values = {
        'url': None,
        'source_site': 'comparis',
        'address': '1010 Lausanne',
        'rooms': 4.5,
        'surface_m2': 100.0,
        'title': 'Lot A1',
    }
    return Listing(**{**values, **changes}).property_key


def test_without_id_the_surface_identifies_the_listing_and_not_the_title():
    assert key() == key(title='Lot B0', url='https://links.comparis.ch/s/c/x')
    assert key() != key(surface_m2=101.0)
    assert key() != key(rooms=3.5)
    assert key() != key(address='1012 Lausanne')


def test_the_site_listing_id_identifies_the_listing_with_or_without_surface():
    assert key(url='https://www.immoscout24.ch/buy/1') != key(url='https://www.immoscout24.ch/buy/2')
    assert key(url='https://www.immoscout24.ch/buy/1') == key(url='https://www.immoscout24.ch/buy/1', surface_m2=None)
    first = key(surface_m2=None, url='https://www.properstar.ch/listing/1?a=1')
    assert first == key(surface_m2=None, url='https://www.properstar.ch/listing/1?a=2', title='Other')
    assert first != key(surface_m2=None, url='https://www.properstar.ch/listing/2?a=1')


def test_without_surface_or_id_the_title_separates_listings():
    assert key(surface_m2=None) != key(surface_m2=None, title='Lot B0')
    assert key(surface_m2=None) == key(surface_m2=None, url='https://links.comparis.ch/s/c/x')


def test_alerts_with_and_without_a_link_are_the_same_listing():
    listings = {}
    for day, url in enumerate([None, 'https://www.immoscout24.ch/buy/1', None, 'https://www.immoscout24.ch/buy/1']):
        listing = Listing(url=url, source_site='immoscout24', address='1010 Lausanne', rooms=4.5, surface_m2=100.0)
        upsert(listings, listing, Observation(NOW + timedelta(days=day), 900000, source='immoscout24'))
    assert [listing.url for listing in listings.values()] == ['https://www.immoscout24.ch/buy/1']

    other = Listing(url='https://www.immoscout24.ch/buy/2', source_site='immoscout24', address='1010 Lausanne', rooms=4.5, surface_m2=100.0)
    upsert(listings, other, Observation(NOW, 950000, source='immoscout24'))
    assert len(listings) == 2


def test_sites_are_kept_separate():
    assert key() != key(source_site='immoscout24')


def record(listings, day, price, **changes):
    listing = Listing(url=None, source_site='comparis', address='Rue du Lac 1', rooms=2.0, surface_m2=50.0, **changes)
    upsert(listings, listing, Observation(NOW + timedelta(days=day), price, source='comparis'))
    return next(iter(listings.values()))


def test_alert_without_price_does_not_hide_the_price_or_a_later_change():
    listings = {}
    record(listings, 0, 900000)
    assert record(listings, 1, None).current_price == 900000
    stored = record(listings, 2, 800000)
    assert [obs.kind for obs in stored.observations] == ['new', 'active', 'price_change']
    assert stored.current_price == 800000


def test_older_email_processed_late_does_not_replace_the_latest_price():
    listings = {}
    record(listings, 3, 850000)
    stored = record(listings, 0, 900000)
    assert stored.current_price == 850000
    assert stored.price_change_pct < 0
    assert [(obs.price, obs.kind) for obs in stored.observations] == [(900000, 'new'), (850000, 'price_change')]


def test_first_and_last_seen_come_from_the_emails():
    listings = {}
    record(listings, 5, 900000)
    record(listings, 9, 900000)
    stored = record(listings, 2, 900000)
    assert stored.first_seen == NOW + timedelta(days=2)
    assert stored.last_seen == NOW + timedelta(days=9)


@pytest.mark.parametrize('expected', EXPECTED_LISTINGS, ids=lambda item: item['address'])
def test_commune_matches_training_set(expected):
    assert extract_commune(expected['address']) == expected['commune']


@pytest.mark.parametrize(
    ('address', 'commune'),
    [
        ('1053 Cugy (VD)', 'Cugy'),
        ('1020 Renens VD', 'Renens'),
        ('Lausanne | 1000 27 Lausanne', 'Lausanne'),
        ('Epalinges, Belle opportunité', 'Epalinges'),
    ],
)
def test_commune_formats_seen_in_real_alerts(address, commune):
    assert extract_commune(address) == commune


def test_commune_is_unknown_for_a_street_only():
    assert extract_commune('Route de Lausanne 1234') is None
    assert extract_commune(None) is None


def test_training_emails_are_stored_as_the_expected_listings():
    listings = {}
    for path in sorted(TRAINING_SET.glob('*/*.eml')):
        message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
        pipeline._process_message(message, listings, {}, listing_filter={})

    assert len(EXPECTED_LISTINGS) == 26
    merged = [listing for listing in listings.values() if len(listing.observations) > 1]
    assert [listing.address for listing in merged] == ['Denges, Route du Lac 11']
    assert len(listings) == 25
    assert {(l.title, l.commune) for l in listings.values()} == {
        (item['title'], item['commune']) for item in EXPECTED_LISTINGS
    }
