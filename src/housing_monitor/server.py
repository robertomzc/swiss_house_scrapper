"""Serve the dashboard on this computer and save the gone marks and favourites made in it."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

from housing_monitor.email_ingestion.model import _dt_from_iso
from housing_monitor.email_ingestion.storage import _atomic_write, load_listings, save_listings
from housing_monitor.pipeline import load_config

_write_lock = Lock()


def _read_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, 'r', encoding='utf-8') as handle:
        return json.load(handle)


def set_gone(key: str, marked_at: str | None, listings_path: str, gone_path: str) -> None:
    """Mark a listing as gone, or bring it back when marked_at is None."""
    listings = load_listings(listings_path)
    listings[key].is_active = marked_at is None

    gone = _read_json(gone_path)
    if marked_at is None:
        gone.pop(key, None)
    else:
        _dt_from_iso(marked_at)  # raises on an invalid date
        gone[key] = marked_at

    # Gone file first: the pipeline reads it at the end of a run, so a mark made during a run is kept.
    _atomic_write(gone_path, json.dumps(gone, ensure_ascii=False, indent=2))
    save_listings(listings, listings_path)


def set_favourite(key: str, starred: bool, listings_path: str, favourites_path: str) -> None:
    """Star a listing, with a copy of its main details so the file reads on its own, or unstar it."""
    if not isinstance(starred, bool):
        raise TypeError('starred must be true or false')
    favourites = _read_json(favourites_path)
    if starred:
        listing = load_listings(listings_path)[key]
        favourites[key] = {
            'starred_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'title': listing.title,
            'address': listing.address,
            'price_chf': listing.current_price,
            'rooms': listing.rooms,
            'surface_m2': listing.surface_m2,
            'source_site': listing.source_site,
            'url': listing.url,
        }
    else:
        favourites.pop(key, None)
    _atomic_write(favourites_path, json.dumps(favourites, ensure_ascii=False, indent=2, sort_keys=True))


def make_server(
    dashboard_path: str, listings_path: str, gone_path: str, favourites_path: str, port: int = 8000
) -> ThreadingHTTPServer:
    changes = {
        '/gone': lambda body: set_gone(body['key'], body['marked_at'], listings_path, gone_path),
        '/favourites': lambda body: set_favourite(body['key'], body['starred'], listings_path, favourites_path),
    }

    class Handler(BaseHTTPRequestHandler):
        def _own_origins(self):
            return [f'http://{host}:{self.server.server_port}' for host in ('localhost', '127.0.0.1')]

        def _send(self, body: bytes, content_type: str):
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/favourites':
                # Another website could read the favourites through a domain pointed at this computer.
                if f"http://{self.headers.get('Host')}" not in self._own_origins():
                    self.send_error(403)
                    return
                with _write_lock:
                    self._send(json.dumps(_read_json(favourites_path)).encode(), 'application/json')
                return
            if self.path != '/':
                self.send_error(404)
                return
            try:
                with open(dashboard_path, 'rb') as handle:
                    page = handle.read()
            except FileNotFoundError:
                self.send_error(404, explain='No dashboard yet. Run "poetry run housing-monitor" first.')
                return
            self._send(page, 'text/html; charset=utf-8')

        def do_POST(self):
            if self.path not in changes:
                self.send_error(404)
                return
            # Without this check, any website open in the browser could change the listings.
            if self.headers.get('Origin') not in self._own_origins():
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                with _write_lock:
                    changes[self.path](body)
            except Exception as error:
                self.log_error('Could not save the change to %s: %r', self.path, error)
                self.send_error(500, explain=repr(error))
                return
            self.send_response(204)
            self.end_headers()

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main():
    cfg = load_config()
    server = make_server(
        cfg.get('dashboard_path', 'data/artifacts/dashboard.html'),
        cfg.get('data_path', 'data/artifacts/listings.json'),
        cfg.get('gone_listings_path', 'data/artifacts/gone_listings.json'),
        cfg.get('favourites_path', 'data/artifacts/favourites.json'),
    )
    print(f'Dashboard: http://localhost:{server.server_port} (Ctrl+C to stop)')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
