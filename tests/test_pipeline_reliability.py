import json
from email.message import EmailMessage

import pytest

import housing_monitor.email_ingestion.imap_client as imap_client
import housing_monitor.pipeline as pipeline
from housing_monitor.email_ingestion.archives import load_processed_messages
from housing_monitor.email_ingestion.storage import load_listings


def make_alert(message_id, date='Tue, 20 Oct 2026 08:12:45 +0000', price='900,000.–'):
    msg = EmailMessage()
    msg['Message-ID'] = message_id
    msg['From'] = 'Immoscout24 <noreply@notification.immoscout24.ch>'
    msg['Subject'] = 'New properties'
    msg['Date'] = date
    msg.set_content(f'1003 Lausanne\n98 m2\n4.5 rooms\nCHF {price}\n')
    return msg


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run the real main() against fake messages, in an empty working directory."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('EMAIL_USER', 'user')
    monkeypatch.setenv('EMAIL_PASSWORD', 'password')

    def _run(*messages):
        monkeypatch.setattr(pipeline, 'fetch_messages', lambda *_args: list(messages))
        pipeline.main()
        artifacts = tmp_path / 'data' / 'artifacts'
        return (
            load_listings(str(artifacts / 'listings.json')),
            load_processed_messages(str(artifacts / 'processed_messages.json')),
        )

    return _run


def test_failing_email_does_not_stop_the_run_and_is_retried(run, monkeypatch):
    real_parse = pipeline.parse_email

    def flaky_parse(msg):
        if msg['Message-ID'] == '<bad@x>':
            raise ValueError('parser bug')
        return real_parse(msg)

    monkeypatch.setattr(pipeline, 'parse_email', flaky_parse)
    listings, processed = run(make_alert('<bad@x>'), make_alert('<good@x>'))
    assert len(listings) == 1
    assert set(processed) == {'<good@x>'}

    monkeypatch.setattr(pipeline, 'parse_email', real_parse)
    _, processed = run(make_alert('<bad@x>'), make_alert('<good@x>'))
    assert set(processed) == {'<good@x>', '<bad@x>'}


def test_email_is_not_marked_processed_when_listings_cannot_be_saved(run, monkeypatch):
    def failing_save(*_args):
        raise OSError('disk full')

    with monkeypatch.context() as patch:
        patch.setattr(pipeline, 'save_listings', failing_save)
        with pytest.raises(OSError):
            run(make_alert('<a@x>'))

    listings, processed = run(make_alert('<a@x>'))
    assert len(listings) == 1
    assert set(processed) == {'<a@x>'}


def test_email_without_listings_is_retried_later(run, monkeypatch):
    monkeypatch.setattr(pipeline, 'parse_email', lambda _msg: [])
    _, processed = run(make_alert('<empty@x>'))
    assert processed == {}


def test_message_id_with_slash_is_processed_and_no_email_is_stored(run, tmp_path):
    listings, processed = run(make_alert('<../ab/cd@x>'))
    assert len(listings) == 1
    assert set(processed) == {'<../ab/cd@x>'}
    assert not list(tmp_path.rglob('*.eml'))


def test_processed_email_is_not_read_twice(run):
    run(make_alert('<a@x>'))
    listings, _ = run(make_alert('<a@x>'))
    assert len(next(iter(listings.values())).observations) == 1


def test_emails_are_processed_in_date_order(run):
    listings, _ = run(
        make_alert('<new@x>', 'Fri, 23 Oct 2026 08:00:00 +0000', '850,000.–'),
        make_alert('<old@x>', 'Tue, 20 Oct 2026 08:00:00 +0000', '900,000.–'),
    )
    listing = next(iter(listings.values()))
    assert [obs.price for obs in listing.observations] == [900000, 850000]
    assert listing.current_price == 850000


def test_unknown_gmail_label_raises_instead_of_returning_no_messages(monkeypatch):
    class FakeMailbox:
        def __init__(self, _host):
            pass

        def login(self, *_args):
            pass

        def select(self, *_args, **_kwargs):
            return 'NO', [b'Unknown mailbox']

        def logout(self):
            pass

    monkeypatch.setattr(imap_client.imaplib, 'IMAP4_SSL', FakeMailbox)
    with pytest.raises(RuntimeError, match='My label'):
        imap_client.fetch_messages('host', 'user', 'password', 'My label', False)


def test_corrupt_processed_index_prints_a_warning(tmp_path, capsys):
    path = tmp_path / 'processed.json'
    path.write_text('{broken')
    assert load_processed_messages(str(path)) == {}
    assert 'WARNING' in capsys.readouterr().out


def test_dashboard_counts_the_emails_read_in_the_last_run(run, tmp_path):
    def new_emails():
        html = (tmp_path / 'data' / 'artifacts' / 'dashboard.html').read_text(encoding='utf-8')
        return html.split(' new emails</p>')[0].split(' · ')[-1]

    run(make_alert('<a@x>'), make_alert('<b@x>'))
    assert new_emails() == '2'
    run(make_alert('<a@x>'), make_alert('<b@x>'), make_alert('<c@x>'))
    assert new_emails() == '1'


def write_gone_file(tmp_path, content):
    path = tmp_path / 'data' / 'artifacts' / 'gone_listings.json'
    path.write_text(content, encoding='utf-8')


def test_gone_listing_stays_gone_until_a_newer_alert(run, tmp_path):
    def dashboard():
        """The active count in the header, and whether a row is drawn as gone."""
        html = (tmp_path / 'data' / 'artifacts' / 'dashboard.html').read_text(encoding='utf-8')
        return html.split(' listings · ')[0].split('>')[-1], ' data-gone ' in html

    alert = make_alert('<a@x>')
    listings, _ = run(alert)
    key = next(iter(listings))
    write_gone_file(tmp_path, json.dumps({key: '2026-10-21T10:00:00.000Z', 'unknown': '2026-10-21T10:00:00.000Z'}))

    listings, _ = run(alert)
    assert [listing.is_active for listing in listings.values()] == [False]
    assert dashboard() == ('0', True)

    for name in ('listings.json', 'processed_messages.json'):  # rebuild everything from the emails
        (tmp_path / 'data' / 'artifacts' / name).unlink()
    listings, _ = run(alert)
    assert [listing.is_active for listing in listings.values()] == [False]
    assert dashboard() == ('0', True)

    listings, _ = run(alert, make_alert('<b@x>', date='Thu, 22 Oct 2026 08:00:00 +0000'))
    assert [listing.is_active for listing in listings.values()] == [True]
    assert dashboard() == ('1', False)


@pytest.mark.parametrize('content', ['{broken', '[]', '{"key": 5}', '{"key": "yesterday"}'])
def test_malformed_gone_file_does_not_stop_the_run(run, tmp_path, capsys, content):
    run(make_alert('<a@x>'))
    write_gone_file(tmp_path, content)

    listings, _ = run(make_alert('<a@x>'))

    assert [listing.is_active for listing in listings.values()] == [True]
    assert 'WARNING' in capsys.readouterr().out
