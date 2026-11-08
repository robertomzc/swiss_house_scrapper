from email.message import EmailMessage
from datetime import datetime, timezone

from housing_monitor.email_ingestion.model import Listing, Observation
from housing_monitor.email_ingestion.storage import upsert
from housing_monitor.email_ingestion.parsers.immoscout24 import parse_email


def make_email(body: str) -> EmailMessage:
    msg = EmailMessage()
    msg.set_payload(body)
    return msg


def test_parse_email_extracts_address_price_rooms_and_surface():
    body = """Here is a new property that meets your search criteria.

Sale - Lausanne 5km - 1.25M

https://u38864477.ct.sendgrid.net/ls/click?upn=test

A Lausanne, 1005 Lausanne
98 m2
3.5 rooms
CHF 1,190,000.–

Search criteria
"""
    msg = make_email(body)

    entries = parse_email(msg)

    assert len(entries) == 1
    assert entries[0]['address'] == 'A Lausanne, 1005 Lausanne'
    assert entries[0]['price'] == 1190000
    assert entries[0]['rooms'] == 3.5
    assert entries[0]['surface_m2'] == 98.0
    assert entries[0]['source_site'] == 'immoscout24'


def test_parse_email_handles_postal_code_location_format():
    body = """Here are 2 new properties that meet your search criteria.

Sale - Lausanne 5km - 1.25M

https://u38864477.ct.sendgrid.net/ls/click?upn=test

1081 Montpreveyres
77 m2
3.5 rooms
CHF 740,000.–

Delete search alert
"""
    msg = make_email(body)

    entries = parse_email(msg)

    assert len(entries) == 1
    assert entries[0]['address'] == '1081 Montpreveyres'
    assert entries[0]['price'] == 740000
    assert entries[0]['rooms'] == 3.5
    assert entries[0]['surface_m2'] == 77.0


def test_upsert_records_duplicate_observation():
    listings = {}
    now = datetime.now(timezone.utc)

    listing = Listing(
        url='https://example.com/place',
        source_site='immoscout24',
        address='A Lausanne, 1005 Lausanne',
        rooms=3.5,
        surface_m2=98.0,
    )
    obs = Observation(observed_at=now, price=1190000, kind='new', source='immoscout24')
    upsert(listings, listing, obs)

    duplicate = Listing(
        url='https://example.com/place-copy',
        source_site='immoscout24',
        address='A Lausanne, 1005 Lausanne',
        rooms=3.5,
        surface_m2=98.0,
    )
    duplicate_obs = Observation(observed_at=now, price=1190000, kind='new', source='immoscout24')
    upsert(listings, duplicate, duplicate_obs)

    stored = next(iter(listings.values()))
    assert any(o.kind == 'duplicate' for o in stored.observations)
    assert stored.observations[-1].kind == 'duplicate'


def test_upsert_records_price_change_observation():
    listings = {}
    now = datetime.now(timezone.utc)

    listing = Listing(
        url='https://example.com/place',
        source_site='comparis',
        address='Route de la Gare 12',
        rooms=2.5,
        surface_m2=60.0,
    )
    first = Observation(observed_at=now, price=900000, kind='new', source='comparis')
    upsert(listings, listing, first)

    newer = Listing(
        url='https://example.com/place',
        source_site='comparis',
        address='Route de la Gare 12',
        rooms=2.5,
        surface_m2=60.0,
    )
    second = Observation(observed_at=now, price=920000, kind='new', source='comparis')
    upsert(listings, newer, second)

    stored = next(iter(listings.values()))
    assert any(o.kind == 'price_change' for o in stored.observations)
    assert stored.observations[-1].kind == 'price_change'


def test_upsert_replaces_homepage_url_with_listing_url_without_downgrading():
    listings = {}
    now = datetime.now(timezone.utc)
    observation = Observation(observed_at=now, price=850000, source='immoscout24')

    upsert(
        listings,
        Listing(
            url='https://www.immoscout24.ch',
            source_site='immoscout24',
            address='Grand-Rue, 1302 Vufflens-la-Ville',
            rooms=4.5,
            surface_m2=112,
        ),
        observation,
    )
    upsert(
        listings,
        Listing(
            url='https://www.immoscout24.ch/buy/4003567023',
            source_site='immoscout24',
            address='Grand-Rue, 1302 Vufflens-la-Ville',
            rooms=4.5,
            surface_m2=112,
        ),
        observation,
    )
    upsert(
        listings,
        Listing(
            url=None,
            source_site='immoscout24',
            address='Grand-Rue, 1302 Vufflens-la-Ville',
            rooms=4.5,
            surface_m2=112,
        ),
        observation,
    )

    stored = next(iter(listings.values()))
    assert stored.url == 'https://www.immoscout24.ch/buy/4003567023'


def test_listing_infers_npa_from_legacy_address():
    listing = Listing.from_dict(
        {
            'url': None,
            'source_site': 'comparis',
            'address': '1003 Lausanne',
        }
    )

    assert listing.npa == 1003


def test_listing_does_not_treat_a_four_digit_street_number_as_an_npa():
    listing = Listing(
        url=None,
        source_site='comparis',
        address='Route de Lausanne 1234',
    )

    assert listing.npa is None


def test_upsert_fills_missing_npa_from_new_email():
    listings = {}
    now = datetime.now(timezone.utc)
    observation = Observation(observed_at=now, price=800000, source='comparis')

    upsert(
        listings,
        Listing(
            url=None,
            source_site='comparis',
            address='Route du Lac 11',
        ),
        observation,
    )
    upsert(
        listings,
        Listing(
            url=None,
            source_site='comparis',
            address='Route du Lac 11',
            npa=1026,
        ),
        observation,
    )

    stored = next(iter(listings.values()))
    assert stored.npa == 1026
