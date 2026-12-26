# Housing Monitor

This project reads apartment alerts from email, extracts the listing details, and stores the results so they can be tracked over time.

## What it does
- connects to the configured Gmail label
- reads alert emails from ImmoScout24, immobilier.ch, Lookmove, Comparis, Newhome and Properstar
- extracts address, price, rooms, and area information
- normalizes the data into one listing model
- keeps the latest listing state in JSON so changes can be observed later

## Project layout
- `src/housing_monitor/email_ingestion/imap_client.py`: Gmail IMAP access
- `src/housing_monitor/email_ingestion/parsers/`: one parser per site, plus shared helpers in `common.py`
- `src/housing_monitor/email_ingestion/model.py`: stored listing/history model
- `src/housing_monitor/email_ingestion/storage.py`: JSON persistence logic
- `src/housing_monitor/email_ingestion/archives.py`: index of processed emails
- `src/housing_monitor/dashboard.py`: dashboard generation
- `src/housing_monitor/pipeline.py`: main processing flow
- `config.yaml`: mailbox and storage settings
- `data/artifacts/listings.json`: saved listing data
- `data/artifacts/processed_messages.json`: processed email index
- `data/artifacts/gone_listings.json`: listings marked as gone, exported from the dashboard (optional)
- `data/artifacts/dashboard.html`: generated dashboard
- `data/email_training_set/`: parser training samples and expected outputs

## Setup
```bash
poetry env use 3.13
poetry install
poetry run python --version
```
The project requires Python 3.13. Run Python and test commands through Poetry
(`poetry run python ...`, `poetry run pytest ...`) so they use the project's
virtual environment instead of a potentially different system interpreter.

Copy `.env.example` to `.env` and fill in your address and a Gmail app password. Never commit `.env`.

## Run
```bash
poetry run housing-monitor
```

The pipeline generates `data/artifacts/dashboard.html` with price/surface and price/room charts, a map of Lausanne, charts of price and price per m² against the straight-line distance to a commune chosen in a dropdown, summary histograms (drawn with Plotly), and an all-listings table. The dashboard can be opened directly as a `file://` URL. It works offline; only listing links need internet. The map background is a rough built-in sketch of the lake and Lausanne. Locations inferred from a postcode or town name are approximate, while exact coordinates are used when available. Click a point to open its listing.

In the "All listings" tab, click a column title to sort (unknown values go last), and use the filters above the table (max price, min rooms, min surface, max CHF/m², place) to narrow the list. A listing missing a filtered value is hidden. The filters apply to the table only, not to the charts or map.

### Hiding listings that are gone
Most sites block automatic link checks, so dead listings are marked by hand:
1. In the "All listings" tab, click "Gone" on a listing whose link is dead. It disappears from the table, scatter charts and map. Only this browser remembers it, until you export.
2. Click "Export gone listings" to download `gone_listings.json`.
3. Move the file to `data/artifacts/`, replacing the previous one, and run the pipeline. The listings are set to inactive in `listings.json` and left out of the whole dashboard, including averages and bar charts.

A listing comes back if an alert arrives after it was marked. To undo a mark before importing it, tick "Show gone listings" and click "Undo". After importing it, remove the entry from `gone_listings.json` and set `is_active` to `true` in `listings.json`.

### How listings are identified
Sites are kept separate, so a flat advertised on two sites appears twice. Within a site, a listing is identified by the site's own listing ID when the link contains one. If either alert has no ID, address, rooms and surface are compared instead, or address, rooms and title when there is no surface.

### Rebuilding the data
Emails are not stored locally; Gmail is the only source. To rebuild everything (for example after a parser fix or a filter change), set `unread_only: false`, move `listings.json` and `processed_messages.json` out of `data/artifacts/`, and run again. Alerts deleted from Gmail cannot be recovered. Keep `gone_listings.json` in place to preserve the gone marks. An email that fails or contains no listing is retried on the next run.

## Parser validation
Downloaded email samples and their expected outputs live under `data/email_training_set/<source>/` and remain separate from generated artifacts.
Samples are committed: remove your address and link tokens before adding one. `tests/test_training_set_privacy.py` checks this.
The corpus-backed parser checks are in `tests/test_email_training_set.py` and can be run with:
```bash
poetry run pytest tests/test_email_training_set.py
```

## Notes
- The project is intentionally simple and focused on email-based listing tracking.
- It is designed to be easy to extend with more parsers or alert sources later.