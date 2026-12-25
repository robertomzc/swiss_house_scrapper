from email.message import EmailMessage

import pytest

from housing_monitor.email_ingestion.parsers import parse_email
from housing_monitor.email_ingestion.parsers.common import detect_source_site


def make_email(sender, body):
    msg = EmailMessage()
    msg['From'] = sender
    msg.set_content(body)
    return msg


@pytest.mark.parametrize(
    ('price_text', 'expected'),
    [
        ('CHF 740,000', 740000),
        ('CHF 740’000.–', 740000),
        ('CHF 1’190’000.–', 1190000),
        ('CHF 1,190,000.–', 1190000),
    ],
)
def test_immoscout_price_formats(price_text, expected):
    msg = make_email('noreply@immoscout24.ch', f'1003 Lausanne\n98 m2\n3.5 rooms\n{price_text}\n')
    assert [entry['price'] for entry in parse_email(msg)] == [expected]


def test_sender_decides_the_source_before_the_body():
    msg = make_email('service@info.comparis.ch', 'CHF 900,000, also on immoscout24.ch')
    assert detect_source_site(msg) == 'comparis'


def test_forwarded_email_still_uses_the_body():
    msg = make_email('friend@example.com', 'CHF 900,000 https://www.lookmove.ch/listing/1')
    assert detect_source_site(msg) == 'lookmove'


def test_second_link_to_the_same_immoscout_listing_does_not_shift_the_others():
    msg = make_email(
        'noreply@immoscout24.ch',
        'https://www.immoscout24.ch/buy/111\nGrand-Rue, 1302 Vufflens\n98 m2\n3.5 rooms\nCHF 740,000.–\n'
        'https://www.immoscout24.ch/buy/111?b=2\n\n'
        'https://www.immoscout24.ch/buy/222\n1041 Poliez\n77 m2\n4.5 rooms\nCHF 840,000.–\n'
        'https://www.immoscout24.ch/buy/111?b=3\n',
    )
    assert [entry['url'] for entry in parse_email(msg)] == [
        'https://www.immoscout24.ch/buy/111',
        'https://www.immoscout24.ch/buy/222',
    ]


@pytest.mark.parametrize('site', ['lookmove', 'properstar', 'immobilier', 'newhome'])
def test_text_fallback_does_not_give_every_listing_the_first_link(site):
    def body(count):
        return ''.join(
            f'{1003 + i} Lausanne\n{3 + i} rooms\n9{i} m2\nCHF 7{i}0,000.–\nhttps://www.{site}.ch/listing/{i}\n\n'
            for i in range(count)
        )

    several = parse_email(make_email(f'a@{site}.ch', body(3)))
    assert len(several) == 3
    assert {entry['url'] for entry in several} == {None}

    single = parse_email(make_email(f'a@{site}.ch', body(1)))
    assert [entry['url'] for entry in single] == [f'https://www.{site}.ch/listing/0']


def test_newhome_text_keeps_a_block_identified_only_by_its_price():
    msg = make_email('no-reply@newhome.ch', '1110 Morges-Est\nSelling price CHF 900,000\n')
    assert [entry['price'] for entry in parse_email(msg)] == [900000]
    msg = make_email('no-reply@newhome.ch', '1026 Denges\nSelling price CHF 900,000\n\n1003 Lausanne\nSelling price CHF 800,000\n')
    assert [entry['price'] for entry in parse_email(msg)] == [900000, 800000]
