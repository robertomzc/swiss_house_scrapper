import json
from http.client import HTTPConnection
from threading import Thread

import pytest

from housing_monitor.email_ingestion.model import Listing
from housing_monitor.email_ingestion.storage import load_listings, save_listings
from housing_monitor.server import make_server

MARKED_AT = '2026-10-21T10:00:00.000Z'


@pytest.fixture
def site(tmp_path):
    """A running server on temporary files, with one listing."""
    listing = Listing(url='https://example.com/buy/1', source_site='example', title='Flat', rooms=3.5)
    listings_path, gone_path = tmp_path / 'listings.json', tmp_path / 'gone.json'
    favourites_path = tmp_path / 'favourites.json'
    save_listings({listing.property_key: listing}, str(listings_path))
    (tmp_path / 'dashboard.html').write_text('the dashboard', encoding='utf-8')
    server = make_server(str(tmp_path / 'dashboard.html'), str(listings_path), str(gone_path), str(favourites_path), port=0)
    Thread(target=server.serve_forever, daemon=True).start()

    class Site:
        key = listing.property_key
        listings_file, gone_file, favourites_file = listings_path, gone_path, favourites_path

        def request(self, method, path, body=None, origin=f'http://localhost:{server.server_port}', host=None):
            connection = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
            headers = {'Origin': origin, 'Host': host or f'localhost:{server.server_port}'}
            connection.request(method, path, body and json.dumps(body), headers)
            response = connection.getresponse()
            return response.status, response.read().decode()

        def is_active(self):
            return load_listings(str(listings_path))[self.key].is_active

    yield Site()
    server.shutdown()
    server.server_close()


def test_only_the_dashboard_is_served(site):
    assert site.request('GET', '/') == (200, 'the dashboard')
    assert site.request('GET', '/listings.json')[0] == 404


def test_mark_and_undo_are_saved_at_once(site):
    assert site.request('POST', '/gone', {'key': site.key, 'marked_at': MARKED_AT})[0] == 204
    assert site.is_active() is False
    assert json.loads(site.gone_file.read_text()) == {site.key: MARKED_AT}

    assert site.request('POST', '/gone', {'key': site.key, 'marked_at': None})[0] == 204
    assert site.is_active() is True
    assert json.loads(site.gone_file.read_text()) == {}


def test_refused_requests_change_nothing(site):
    before = site.listings_file.read_text()
    mark = {'key': site.key, 'marked_at': MARKED_AT}

    assert site.request('POST', '/gone', mark, origin='https://evil.example')[0] == 403
    assert site.request('POST', '/gone', {**mark, 'key': 'unknown'})[0] == 500
    assert site.request('POST', '/gone', {**mark, 'marked_at': 'yesterday'})[0] == 500
    assert not site.gone_file.exists()

    site.gone_file.write_text('{broken')
    assert site.request('POST', '/gone', mark)[0] == 500
    assert site.gone_file.read_text() == '{broken'
    assert site.listings_file.read_text() == before


def test_favourites_are_saved_with_their_details_and_read_back(site):
    assert site.request('GET', '/favourites') == (200, '{}')
    assert site.request('POST', '/favourites', {'key': site.key, 'starred': True})[0] == 204
    saved = json.loads(site.favourites_file.read_text())[site.key]
    assert (saved['title'], saved['rooms'], saved['url']) == ('Flat', 3.5, 'https://example.com/buy/1')
    assert json.loads(site.request('GET', '/favourites')[1]).keys() == {site.key}

    assert site.request('POST', '/favourites', {'key': site.key, 'starred': False})[0] == 204
    assert json.loads(site.favourites_file.read_text()) == {}


def test_refused_favourite_requests_change_nothing(site):
    star = {'key': site.key, 'starred': True}
    assert site.request('POST', '/favourites', star, origin='https://evil.example')[0] == 403
    assert site.request('POST', '/favourites', {**star, 'key': 'unknown'})[0] == 500
    assert site.request('POST', '/favourites', {**star, 'starred': 'yes'})[0] == 500
    assert not site.favourites_file.exists()
    assert site.request('GET', '/favourites', host='evil.example:80')[0] == 403
