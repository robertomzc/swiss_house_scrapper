import json
import re
from collections import Counter
from email import policy
from email.parser import BytesParser
from html import unescape
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import housing_monitor.email_ingestion.parsers as email_parsers
from housing_monitor.email_ingestion.parsers import immobilier, parse_email
from housing_monitor.email_ingestion.parsers.common import (
    email_to_text,
    extract_address,
    extract_price,
)
from housing_monitor.pipeline import _message_observed_at


TRAINING_SET = Path(__file__).parents[1] / 'data' / 'email_training_set'
EMAIL_SAMPLES = sorted(TRAINING_SET.glob('*/*.eml'))


def test_training_set_contains_email_samples():
    assert EMAIL_SAMPLES


@pytest.mark.parametrize('email_path', EMAIL_SAMPLES, ids=lambda path: path.name)
def test_training_email_parses_using_expected_source(email_path):
    expected_path = email_path.with_suffix('.expected.json')
    assert expected_path.is_file(), f'Missing expected output for {email_path.name}'

    expected = json.loads(expected_path.read_text(encoding='utf-8'))
    assert expected, f'Expected output is empty for {email_path.name}'
    expected_sources = {listing['source_site'] for listing in expected}

    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    parsed = parse_email(message)

    assert parsed, f'No listings parsed from {email_path.name}'
    assert {listing['source_site'] for listing in parsed} == expected_sources


@pytest.mark.parametrize('email_path', EMAIL_SAMPLES, ids=lambda path: path.name)
def test_training_listing_count_and_numeric_fields_match_expected(email_path):
    expected = json.loads(
        email_path.with_suffix('.expected.json').read_text(encoding='utf-8')
    )
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    parsed = parse_email(message)
    email_npas = {
        int(npa)
        for npa in re.findall(r'(?<!\d)\d{4}(?!\d)', email_to_text(message))
    }

    expected_signatures = Counter(
        (
            listing.get('rooms'),
            listing.get('surface_m2'),
            (listing.get('observations') or [{}])[-1].get('price'),
            listing.get('address'),
            listing.get('npa') if listing.get('npa') in email_npas else None,
            listing.get('title'),
        )
        for listing in expected
    )
    actual_signatures = Counter(
        (
            listing.get('rooms'),
            listing.get('surface_m2'),
            listing.get('price'),
            listing.get('address'),
            listing.get('npa'),
            listing.get('title'),
        )
        for listing in parsed
    )

    assert len(parsed) == len(expected)
    assert actual_signatures == expected_signatures


@pytest.mark.parametrize('email_path', EMAIL_SAMPLES, ids=lambda path: path.name)
def test_training_dates_and_links_match_the_email(email_path):
    expected = json.loads(email_path.with_suffix('.expected.json').read_text(encoding='utf-8'))
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())

    sent_at = _message_observed_at(message).astimezone(ZoneInfo('Europe/Zurich'))
    for listing in expected:
        assert listing['first_seen'] == f'{sent_at:%Y-%m-%d}'
        assert [obs['observed_at'] for obs in listing['observations']] == [f'{sent_at:%Y-%m-%d - %H:%M:00}']

    # A listing has several tracking links, so the parser may pick another one than the expected file.
    content = unescape(''.join(part.get_content() for part in message.walk() if not part.is_multipart()))
    for listings in (expected, parse_email(message)):
        urls = [listing['url'] for listing in listings]
        assert all(url in content for url in urls)
        assert len(set(urls)) == len(urls)


def test_immobilier_text_fallback_can_find_listing_urls(monkeypatch):
    email_path = TRAINING_SET / 'immobilier' / 'immobilier_001.eml'
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    monkeypatch.setattr(immobilier, '_parse_html_listings', lambda _msg: [])

    parsed = parse_email(message)

    assert parsed
    assert all(listing['source_site'] == 'immobilier' for listing in parsed)


def test_immoscout_training_urls_match_listings_not_municipality_guide():
    email_path = TRAINING_SET / 'immoscout24' / 'immoscout24_001.eml'
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    parsed = parse_email(message)

    urls_by_address = {listing['address']: listing['url'] for listing in parsed}
    assert '/buy/4003567023?' in urls_by_address['Grand-Rue, 1302 Vufflens-la-Ville']
    assert '/buy/4003567001?' in urls_by_address['1041 Poliez-Pittet']
    assert all('municipality-guide' not in url for url in urls_by_address.values())
    assert all('utm_content=00000000-' in url for url in urls_by_address.values())


@pytest.mark.parametrize(
    'sample',
    [
        'comparis/comparis_001.eml',
        'comparis/comparis_002.eml',
    ],
)
def test_comparis_training_urls_match_listing_cards(sample):
    email_path = TRAINING_SET / sample
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    parsed = parse_email(message)

    assert parsed
    assert all(
        listing['url']
        and listing['url'].startswith('https://links.comparis.ch/s/c/')
        for listing in parsed
    )


@pytest.mark.parametrize(
    ('price_text', 'expected_price'),
    [
        ('CHF 960,000', 960000),
        ('CHF 1,190,000.–', 1190000),
        ('CHF 1’190’000', 1190000),
        ('CHF 850,000.–', 850000),
        ('CHF 800 000', 800000),
        ('CHF 800\u202f000', 800000),
        ('CHF 740,000', 740000),
        ('CHF 950 000 110 m²', 950000),
        ('CHF 1 190 000 117 m2', 1190000),
        ("CHF 950'000 110,5 m²", 950000),
        ('CHF 950 000 120 pièces', 950000),
    ],
)
def test_training_price_formats_parse_as_chf_integers(price_text, expected_price):
    assert extract_price(price_text) == expected_price


def test_address_extraction_drops_trailing_rooms_from_postcode_location():
    assert extract_address('1003 Lausanne 4.5') == '1003 Lausanne'


@pytest.mark.parametrize(
    ('sample', 'price', 'surface', 'expected_title'),
    [
        (
            'immobilier/immobilier_001.eml',
            1190000,
            117,
            'Appartement 4.5 pièces - Denges',
        ),
        (
            'immoscout24/immoscout24_001.eml',
            850000,
            112,
            '4.5 rooms - Vufflens-la-Ville',
        ),
        (
            'immoscout24/immoscout24_001.eml',
            970000,
            121,
            '4.5 rooms - Poliez-Pittet',
        ),
        (
            'poperstar/poperstar_001.eml',
            1060000,
            None,
            'COUP DE COEUR ATTIQUE NEUF AVEC GRANDE TERRASSE',
        ),
        (
            'poperstar/poperstar_001.eml',
            995000,
            None,
            'COUP DE CŒUR NOUVEAU QUARTIER ÉCOLOGIQUE DANS UN ECRIN DE VERDURE',
        ),
    ],
)
def test_training_listing_titles_are_extracted_without_layout_noise(
    sample, price, surface, expected_title
):
    email_path = TRAINING_SET / sample
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    parsed = parse_email(message)

    matches = [
        listing
        for listing in parsed
        if listing.get('price') == price and listing.get('surface_m2') == surface
    ]
    assert len(matches) == 1
    assert matches[0]['title'] == expected_title


def test_properstar_district_address_does_not_include_listing_title():
    email_path = TRAINING_SET / 'poperstar' / 'poperstar_001.eml'
    message = BytesParser(policy=policy.default).parsebytes(email_path.read_bytes())
    parsed = parse_email(message)

    district_listings = [
        listing
        for listing in parsed
        if listing.get('price') in (1060000, 995000)
    ]
    assert len(district_listings) == 2
    assert {listing['address'] for listing in district_listings} == {
        'Lausanne (district)'
    }


def test_comparis_listing_without_specific_url_has_no_url():
    from email.message import EmailMessage

    message = EmailMessage()
    message.set_content(
        'Lumineux appartement\n'
        'CHF 900,000\n'
        '1003 Lausanne\n'
        '4.5 rooms | 110 m²\n'
    )

    parsed = email_parsers.parse_comparis_email(message)

    assert len(parsed) == 1
    assert parsed[0]['url'] is None
