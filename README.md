# Housing Monitor

Reads apartment and house alerts from a Gmail label, extracts the listings, and shows them in a dashboard so you can spot good deals around Lausanne.

Supported alert senders: ImmoScout24, immobilier.ch, Lookmove, Comparis, Newhome and Properstar.

## How it works
1. Connect to Gmail and read the configured label.
2. Pick the parser for the sender and extract address, price, rooms and surface.
3. Keep listings inside the price and room limits set in `config.yaml`.
4. Save each listing and its price history in `data/artifacts/listings.json`, then mark the email as processed.
5. Generate `data/artifacts/dashboard.html`.

An email that fails, or has no listing, is retried on the next run. Emails are never changed or deleted in Gmail, and they are not stored locally.

## Setup
```bash
poetry python install 3.13   # only if you don't have Python 3.13
poetry env use 3.13
poetry install
```
Always run commands through Poetry (`poetry run ...`) so they use the project's environment, not the system Python.

Copy `.env.example` to `.env` and fill in your address and a Gmail app password. `.env` is ignored by git. Never put real values in `.env.example`.

## Run
```bash
poetry run housing-monitor
poetry run pytest
```
Then start the dashboard and open http://localhost:8000:
```bash
poetry run housing-dashboard
```
It is only reachable from your own computer. You can also open `data/artifacts/dashboard.html` directly: it is one file that works offline, except for the links to the listings, but gone marks are then not saved to `listings.json`.

## The dashboard
- Charts of price against surface and rooms, price and price per m² against the distance to a commune you pick, and a few histograms.
- A rough map of Lausanne with the listings. Positions come from the postcode or town, so they are approximate.
- Click a point to open the listing in a new tab. The dashboard then asks if it is still there. Points whose alert had no link do nothing.
- An "All listings" table. Click a column title to sort; use the filters above it (max price, min rooms, min surface, max CHF/m², place, favourites only). Filters only affect the table. A listing missing a filtered value is hidden, for example Properstar alerts have no surface.

### Hiding listings that are gone
Sites block automatic link checks, so you mark dead listings by hand. With `housing-dashboard` running:
1. Click a point in a chart or on the map, and check the listing in the new tab.
2. Back in the dashboard, click "Gone" in the dialog. The "Gone" button in the "Listings" tab does the same.

The listing gets `"is_active": false` in `listings.json` at once, and its points turn into grey circles. The mark is also kept in `gone_listings.json`, so it stays after a pipeline run, even when `listings.json` is rebuilt. Tick "Hide gone" to hide these listings. They don't count in the totals, averages and band charts, which change on the next pipeline run.

To undo, click "Undo" on its row in the "Listings" tab. A listing also comes back if a newer alert arrives for it.

If you opened the dashboard as a file, marks stay in that browser. Click "Export gone", move the downloaded `gone_listings.json` into `data/artifacts/` (it replaces the marks already there) and run the pipeline.

### Favourites
With `housing-dashboard` running, click ☆ on a row in the "Listings" tab, or "Add to favourites" in the dialog after clicking a point. The star is saved at once in `data/artifacts/favourites.json`, with the title, address, price, rooms, surface, source and link of the listing, so the file reads on its own. Favourites show as orange stars in the charts and on the map. Tick "Favourites only" to see just them in the table. Click ★ to remove one.

Opened as a file, the dashboard can't show or change favourites.

## Private data
`data/artifacts/` is ignored by this public repository. Listing links contain tokens from the alert emails, so the folder is its own git repository, linked to the private `robertomzc/swiss_house_data`. To share the favourites, commit and push from there:
```bash
cd data/artifacts
git add favourites.json
git commit -m "Update favourites"
git push -u origin main
```
On another computer, clone it into the folder: `git clone git@github.com:robertomzc/swiss_house_data.git data/artifacts`.

## Good to know
- **Same listing or not:** sites are kept separate, so a flat on two sites appears twice. Within a site, the site's listing ID is used when the link has one. Otherwise address, rooms and surface (or title) are compared. If an alert has no link, two similar flats can be mixed up.
- **Price history:** follows the date of each email, so a late email doesn't overwrite a newer price.
- **Parsers never open links** from the emails.

## Rebuilding the data
Gmail is the only source. To rebuild everything (after a parser fix, for example), move `listings.json` and `processed_messages.json` out of `data/artifacts/` and run again. Keep `gone_listings.json` to preserve the gone marks. Emails deleted from Gmail can't be recovered.

## Parser samples
`data/email_training_set/<site>/` holds real emails with the expected result for each, and `tests/test_email_training_set.py` checks them. To add one, run `poetry run python src/housing_monitor/email_ingestion/export_email_samples.py` (it saves to `data/sample_emails/`, which is ignored), pick an email, then remove your address and link tokens before copying it in. `tests/test_training_set_privacy.py` fails if they are still there.

## Code map
- `src/housing_monitor/pipeline.py`: the main flow
- `src/housing_monitor/dashboard.py`: the dashboard
- `src/housing_monitor/server.py`: serves the dashboard and saves the gone marks and favourites
- `src/housing_monitor/email_ingestion/`: Gmail access (`imap_client.py`), one parser per site (`parsers/`), the listing model (`model.py`), JSON storage (`storage.py`) and the processed-email index (`archives.py`)
- `config.yaml`: label, file paths, price and room limits
