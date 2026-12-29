"""Serve the dashboard on this computer and save the gone marks made in it."""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

from housing_monitor.email_ingestion.model import _dt_from_iso
from housing_monitor.email_ingestion.storage import _atomic_write, load_listings, save_listings
from housing_monitor.pipeline import load_config

_write_lock = Lock()


def set_gone(key: str, marked_at: str | None, listings_path: str, gone_path: str) -> None:
    """Mark a listing as gone, or bring it back when marked_at is None."""
    listings = load_listings(listings_path)
    listings[key].is_active = marked_at is None

    gone = {}
    if os.path.exists(gone_path):
        with open(gone_path, 'r', encoding='utf-8') as handle:
            gone = json.load(handle)
    if marked_at is None:
        gone.pop(key, None)
    else:
        _dt_from_iso(marked_at)  # raises on an invalid date
        gone[key] = marked_at

    # Gone file first: the pipeline reads it at the end of a run, so a mark made during a run is kept.
    _atomic_write(gone_path, json.dumps(gone, ensure_ascii=False, indent=2))
    save_listings(listings, listings_path)


def make_server(dashboard_path: str, listings_path: str, gone_path: str, port: int = 8000) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != '/':
                self.send_error(404)
                return
            try:
                with open(dashboard_path, 'rb') as handle:
                    page = handle.read()
            except FileNotFoundError:
                self.send_error(404, explain='No dashboard yet. Run "poetry run housing-monitor" first.')
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self):
            if self.path != '/gone':
                self.send_error(404)
                return
            # Without this check, any website open in the browser could change the listings.
            own_origins = [f'http://{host}:{self.server.server_port}' for host in ('localhost', '127.0.0.1')]
            if self.headers.get('Origin') not in own_origins:
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                with _write_lock:
                    set_gone(body['key'], body['marked_at'], listings_path, gone_path)
            except Exception as error:
                self.log_error('Could not save the gone mark: %r', error)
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
    )
    print(f'Dashboard: http://localhost:{server.server_port} (Ctrl+C to stop)')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
