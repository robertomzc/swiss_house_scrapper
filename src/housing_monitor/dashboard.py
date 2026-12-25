from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from statistics import mean, median
from typing import Any, Iterable
from urllib.parse import urlsplit

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from housing_monitor.email_ingestion.model import _dt_from_iso, extract_npa


_POSTCODE_CENTERS = {
    "1000": (46.566047, 6.689296),
    "1000-25": (46.5737, 6.6987),
    "1000-26": (46.5534, 6.6971),
    "1000-27": (46.5417, 6.6815),
    "1003": (46.520032, 6.630497),
    "1004": (46.528907, 6.617826),
    "1005": (46.521731, 6.643181),
    "1006": (46.5112, 6.6371),
    "1007": (46.5177, 6.6090),
    "1008": (46.544952, 6.600776),
    "1009": (46.488358, 6.655733),
    "1010": (46.537748, 6.655255),
    "1011": (46.5249, 6.6431),
    "1012": (46.527150, 6.656556),
    "1015": (46.5211, 6.5759),
    "1018": (46.5379, 6.6293),
    "1020": (46.535285, 6.589667),
    "1022": (46.528476, 6.575775),
    "1023": (46.556303, 6.577761),
    "1026": (46.534817, 6.538241),
    "1028": (46.494107, 6.529111),
    "1030": (46.553432, 6.550766),
    "1033": (46.582176, 6.595760),
    "1036": (46.591205, 6.567349),
    "1040": (46.646880, 6.630558),
    "1041": (46.630980, 6.680325),
    "1052": (46.559325, 6.638705),
    "1055": (46.598163, 6.691728),
    "1062": (46.653623, 6.739940),
    "1066": (46.550708, 6.668504),
    "1070": (46.494461, 6.777825),
    "1072": (46.538327, 6.763261),
    "1077": (46.573747, 6.780229),
    "1081": (46.581283, 6.730502),
    "1090": (46.521525, 6.705366),
    "1091": (46.505129, 6.724871),
    "1095": (46.487557, 6.688063),
    "1110": (46.494968, 6.505451),
    "1112": (46.530336, 6.496816),
    "1124": (46.586053, 6.511944),
    "1302": (46.575418, 6.537313),
    "1304": (46.613493, 6.496868),
    "1306": (46.628589, 6.549652),
    "1315": (46.654509, 6.504814),
    "1510": (46.668096, 6.790222),
    "1608": (46.577559, 6.847400),
    "1615": (46.528903, 6.848123),
    "1673": (46.607146, 6.816060),
}

_OPEN_LISTING_ON_CLICK = """
document.getElementById('{plot_id}').on('plotly_click', event => {
  const url = event.points[0].customdata;
  if (url) window.open(url, '_blank', 'noopener');
});
"""

_LISTING_FIELDS = (
    ("Title", "title"),
    ("Address", "address"),
    ("Source", "source_site"),
    ("Listing type", "listing_type"),
    ("Postal code", "npa"),
    ("Commune", "commune"),
    ("Canton", "canton"),
    ("Rooms", "rooms"),
    ("Surface (m²)", "surface_m2"),
    ("Land (m²)", "land_m2"),
    ("Year built", "year_built"),
    ("Latitude", "lat"),
    ("Longitude", "lng"),
    ("First seen", "first_seen"),
    ("Last seen", "last_seen"),
    ("External ID", "external_id"),
    ("Property key", "property_key"),
)


def _as_listing_records(entries: Iterable[Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for item in entries:
        if hasattr(item, "to_dict"):
            item = item.to_dict()
        if isinstance(item, dict):
            record = dict(item)
            if record.get("npa") is None:
                record["npa"] = extract_npa(record.get("address"))
            records.append(record)
    return records


def _price_for(record: dict[str, Any]) -> float | None:
    for obs in reversed(record.get("observations") or []):
        if isinstance(obs, dict) and obs.get("price") is not None:
            return float(obs["price"])
    for key in ("current_price", "price_chf", "price"):
        value = record.get(key)
        if value is not None:
            return float(value)
    return None


def _rooms_for(record: dict[str, Any]) -> float | None:
    value = record.get("rooms")
    if value is not None:
        return float(value)
    return None


def _surface_for(record: dict[str, Any]) -> float | None:
    for key in ("surface_m2", "area_m2"):
        value = record.get(key)
        if value is not None:
            return float(value)
    return None


def _days_since_last_seen(record: dict[str, Any]) -> int | None:
    last_seen = record.get("last_seen")
    if not last_seen:
        return None
    return max((datetime.now(timezone.utc) - _dt_from_iso(last_seen)).days, 0)


def _listing_url(record: dict[str, Any]) -> str | None:
    value = record.get("url")
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return value


def _postcode_for_record(record: dict[str, Any]) -> str | None:
    candidates = [str(record.get(field) or "") for field in ("address", "title", "commune")]
    for candidate in candidates:
        district = re.search(r"\b1000\s+lausanne\s+(25|26|27)\b", candidate, re.IGNORECASE)
        if district:
            return f"1000-{district.group(1)}"
    explicit_postcode = record.get("npa")
    if explicit_postcode is not None and str(explicit_postcode) in _POSTCODE_CENTERS:
        return str(explicit_postcode)
    for candidate in candidates:
        postcode = extract_npa(candidate)
        if postcode is not None and str(postcode) in _POSTCODE_CENTERS:
            return str(postcode)
    return None


def _map_location(record: dict[str, Any], index: int) -> tuple[float, float, str] | None:
    latitude = record.get("lat")
    longitude = record.get("lng")
    if latitude is not None and longitude is not None:
        latitude = float(latitude)
        longitude = float(longitude)
        if math.isfinite(latitude) and math.isfinite(longitude):
            return latitude, longitude, "Exact listing coordinates"

    postcode = _postcode_for_record(record)
    center = _POSTCODE_CENTERS.get(postcode) if postcode is not None else None
    if center is None:
        return None

    latitude, longitude = center
    angle = index * 2.399963229728653
    radius = 0.00035 + (index % 5) * 0.00012
    latitude += math.sin(angle) * radius
    longitude += math.cos(angle) * radius / math.cos(math.radians(latitude))
    return latitude, longitude, f"Approximate center of postal code {postcode}"


def _listing_details(record: dict[str, Any]) -> str:
    details = []
    for label, key in _LISTING_FIELDS:
        value = record.get(key)
        if value is not None and value != "":
            details.append(f"<strong>{escape(label)}:</strong> {escape(str(value))}")

    price = _price_for(record)
    if price is not None:
        details.append(f"<strong>Current price:</strong> {price:,.0f} CHF")

    observations = record.get("observations") or []
    if observations:
        history = []
        for observation in observations:
            if not isinstance(observation, dict):
                continue
            observed_at = observation.get("observed_at") or "Unknown date"
            observed_price = observation.get("price")
            price_text = f"{float(observed_price):,.0f} CHF" if observed_price is not None else "No price"
            kind = observation.get("kind") or "unknown"
            source = observation.get("source") or "unknown"
            history.append(
                f"{escape(str(observed_at))}: {price_text} ({escape(str(kind))}, {escape(str(source))})"
            )
        if history:
            details.append(f"<strong>Price history:</strong> {'; '.join(history)}")

    return "<br>".join(details)


def _listing_tooltip(record: dict[str, Any]) -> str:
    address = record.get("address") or record.get("title") or "-"
    source = record.get("source_site") or record.get("source") or "-"
    surface = _surface_for(record)
    rooms = _rooms_for(record)
    price = _price_for(record)
    values = (
        ("Address", address),
        ("Surface", f"{surface:g} m²" if surface is not None else "-"),
        ("Rooms", f"{rooms:g}" if rooms is not None else "-"),
        ("Source", source),
        ("Current price", f"{price:,.0f} CHF" if price is not None else "-"),
    )
    return "<br>".join(
        f"<b>{label}:</b> {escape(str(value))}" for label, value in values
    )


def _band_distribution(values: list[float], bands: list[tuple[str, float, float | None]]) -> dict[str, int]:
    counts = {label: 0 for label, _, _ in bands}
    for value in values:
        for label, lower, upper in bands:
            if upper is None:
                if value >= lower:
                    counts[label] += 1
                    break
            elif lower <= value < upper:
                counts[label] += 1
                break
    return counts


def summarize_listings(listings: Any, alert_count: int | None = None) -> dict[str, Any]:
    if isinstance(listings, (str, Path)):
        path = Path(listings)
        if not path.exists():
            return {
                "alert_count": alert_count or 0,
                "total_listings": 0,
                "average_price_chf": None,
                "median_price_chf": None,
                "average_rooms": None,
                "average_surface_m2": None,
                "price_per_m2": None,
                "by_source": {},
                "price_bands": {},
                "room_bands": {},
                "surface_bands": {},
                "latest_listing": None,
            }
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        listings = data

    records = _as_listing_records(listings.values() if isinstance(listings, dict) else listings)
    valid_prices = [value for value in (_price_for(record) for record in records) if value is not None]
    valid_rooms = [value for value in (_rooms_for(record) for record in records) if value is not None]
    valid_surface = [value for value in (_surface_for(record) for record in records) if value is not None]

    prices_per_m2 = [
        price / surface
        for price, surface in ((_price_for(record), _surface_for(record)) for record in records)
        if price is not None and surface
    ]

    by_source = Counter()
    for record in records:
        key = str(record.get("source_site") or record.get("source") or "unknown")
        by_source[key] += 1

    price_bands = _band_distribution(
        valid_prices,
        [("< 500k", 0, 500000), ("500k - 1.0M", 500000, 1000000), ("1.0M - 1.5M", 1000000, 1500000), ("> 1.5M", 1500000, None)],
    )
    room_bands = _band_distribution(valid_rooms, [("< 2", 0, 2), ("2 - 2.5", 2, 3), ("3 - 3.5", 3, 4), ("4 - 4.5", 4, 5), ("5+", 5, None)])
    surface_bands = _band_distribution(valid_surface, [("< 40 m²", 0, 40), ("40 - 60 m²", 40, 60), ("60 - 90 m²", 60, 90), ("> 90 m²", 90, None)])

    summary = {
        "alert_count": alert_count if alert_count is not None else len(records),
        "total_listings": len(records),
        "average_price_chf": round(mean(valid_prices), 2) if valid_prices else None,
        "median_price_chf": round(median(valid_prices), 2) if valid_prices else None,
        "average_rooms": round(mean(valid_rooms), 2) if valid_rooms else None,
        "average_surface_m2": round(mean(valid_surface), 2) if valid_surface else None,
        "price_per_m2": round(mean(prices_per_m2), 2) if prices_per_m2 else None,
        "by_source": dict(sorted(by_source.items())),
        "price_bands": price_bands,
        "room_bands": room_bands,
        "surface_bands": surface_bands,
        "latest_listing": None,
    }

    if records:
        newest = max(records, key=lambda rec: rec.get("last_seen") or rec.get("first_seen") or "")
        summary["latest_listing"] = {
            "title": newest.get("title") or newest.get("address") or "Listing",
            "source_site": newest.get("source_site") or newest.get("source") or "unknown",
            "price_chf": _price_for(newest),
            "address": newest.get("address"),
        }
    return summary


def _chart_html(figure: go.Figure, chart_id: str, height: int = 360) -> str:
    figure.update_layout(
        template="plotly_white", height=height, margin={"l": 60, "r": 20, "t": 20, "b": 50}, showlegend=False
    )
    return figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=chart_id,
        config={"displaylogo": False, "responsive": True},
        post_script=_OPEN_LISTING_ON_CLICK,
    )


def _bar_chart(items: dict[str, int], chart_id: str) -> str:
    figure = go.Figure(go.Bar(x=list(items), y=list(items.values()), text=list(items.values()), hoverinfo="skip"))
    figure.update_xaxes(type="category")
    return _chart_html(figure, chart_id, height=260)


def _listing_markers(points: list[dict[str, Any]], x_key: str, y_key: str, marker: dict[str, Any]) -> go.Scatter:
    return go.Scatter(
        x=[point[x_key] for point in points],
        y=[point[y_key] for point in points],
        customdata=[point["url"] for point in points],
        text=[point["tooltip"] for point in points],
        hovertemplate="%{text}<extra></extra>",
        mode="markers",
        marker={"size": 10, "opacity": 0.8, "line": {"color": "white", "width": 1}, **marker},
    )


def _scatter_chart(
    points: list[dict[str, Any]], x_key: str, y_key: str, x_title: str, y_title: str, chart_id: str, color: str
) -> str:
    points = [point for point in points if point[x_key] is not None and point[y_key] is not None]
    if not points:
        return "<div class='empty'>Not enough listing data for this chart.</div>"
    figure = go.Figure(_listing_markers(points, x_key, y_key, {"color": color}))
    figure.update_xaxes(title=x_title)
    figure.update_yaxes(title=y_title)
    return _chart_html(figure, chart_id)


def _map_chart(points: list[dict[str, Any]]) -> str:
    if not points:
        return "<div class='empty'>No listing can be placed on the map.</div>"
    priced = [point for point in points if point["price"] is not None]
    unpriced = [point for point in points if point["price"] is None]
    price_colors = {
        "color": [point["price"] for point in priced],
        "colorscale": [[0, "#1b5fda"], [1, "#da1b1b"]],
        "colorbar": {"title": "CHF"},
    }
    figure = go.Figure([
        _listing_markers(unpriced, "lng", "lat", {"color": "#64748b"}),
        _listing_markers(priced, "lng", "lat", price_colors),
    ])
    figure.update_xaxes(title="Longitude (°E)")
    # A degree of latitude is longer than a degree of longitude here.
    figure.update_yaxes(title="Latitude (°N)", scaleanchor="x", scaleratio=1 / math.cos(math.radians(46.5)))
    return _chart_html(figure, "listing-map", height=420)


def generate_dashboard(listings: Any, output_path: str | None = None, alert_count: int | None = None) -> tuple[str, dict[str, Any]]:
    summary = summarize_listings(listings, alert_count=alert_count)
    target = output_path or "data/artifacts/dashboard.html"
    html_path = Path(target)
    html_path.parent.mkdir(parents=True, exist_ok=True)

    records = _as_listing_records(listings.values() if isinstance(listings, dict) else listings)
    if isinstance(listings, (str, Path)):
        path = Path(listings)
        if path.exists():
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            records = _as_listing_records(data.values() if isinstance(data, dict) else data)

    rows = []
    chart_data = []
    map_data = []
    for index, record in enumerate(records):
        price = _price_for(record)
        title = str(record.get("title") or record.get("address") or "Listing")
        source = str(record.get("source_site") or record.get("source") or "unknown")
        address = str(record.get("address") or "-")
        url = _listing_url(record)
        details = _listing_details(record)
        days_since_seen = _days_since_last_seen(record)
        tooltip = _listing_tooltip(record)
        title_cell = escape(title)
        if url:
            title_cell = (
                f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">'
                f"{title_cell}</a>"
            )
        rows.append(
            """
            <tr>
              <td>{title}</td>
              <td>{source}</td>
              <td>{address}</td>
              <td>{npa}</td>
              <td>{price}</td>
              <td>{rooms}</td>
              <td>{surface}</td>
              <td class="days-since-seen">{days_since_seen}</td>
              <td><details><summary>All details</summary><div class="listing-details">{details}</div></details></td>
            </tr>
            """.format(
                title=title_cell,
                source=escape(source),
                address=escape(address),
                npa=escape(str(record.get("npa") or "-")),
                price=escape(f"{price:,.0f}" if price is not None else "-"),
                rooms=escape(str(_rooms_for(record)) if _rooms_for(record) is not None else "-"),
                surface=escape(str(_surface_for(record)) if _surface_for(record) is not None else "-"),
                days_since_seen=days_since_seen if days_since_seen is not None else "-",
                details=details or "<span class='empty'>No additional details</span>",
            )
        )

        point = {
            "title": title,
            "url": url,
            "price": price,
            "surface": _surface_for(record),
            "rooms": _rooms_for(record),
            "pricePerM2": price / _surface_for(record)
            if price is not None and _surface_for(record) not in (None, 0)
            else None,
            "tooltip": tooltip,
        }
        chart_data.append(point)
        map_location = _map_location(record, index)
        if map_location is not None:
            latitude, longitude, _ = map_location
            map_data.append(
                {
                    **point,
                    "lat": latitude,
                    "lng": longitude,
                }
            )

    price_chart = _bar_chart(summary["price_bands"], "price-bands-chart")
    room_chart = _bar_chart(summary["room_bands"], "room-bands-chart")
    surface_chart = _bar_chart(summary["surface_bands"], "surface-bands-chart")

    unlocated_count = len(records) - len(map_data)
    price_surface_chart = _scatter_chart(
        chart_data, "surface", "price", "Surface (m²)", "Price (CHF)", "price-surface-chart", "#2563eb"
    )
    price_rooms_chart = _scatter_chart(
        chart_data, "rooms", "price", "Rooms", "Price (CHF)", "price-rooms-chart", "#0f766e"
    )
    sqm_surface_chart = _scatter_chart(
        chart_data, "surface", "pricePerM2", "Surface (m²)", "Price per m² (CHF)", "sqm-surface-chart", "#ea580c"
    )

    html = f"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Housing Monitor Dashboard</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    :root {{ --bg:#f5f7fb; --panel:#fff; --border:#dfe6f1; --text:#1f2937; --muted:#64748b; --accent:#2563eb; --success:#0f766e; --warn:#a16207; }}
    * {{ box-sizing: border-box; }}
    body {{ font-family: Arial, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 24px; }}
    .container {{ max-width: 1280px; margin: 0 auto; }}
    h1 {{ margin-bottom: 8px; }}
    h2 {{ margin-top: 0; margin-bottom: 12px; }}
    .subtitle {{ color: var(--muted); margin-bottom: 24px; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 18px; box-shadow: 0 2px 10px rgba(15,23,42,.04); }}
    .card small {{ display: block; color: var(--muted); }}
    .card strong {{ display: block; font-size: 1.8rem; margin-top: 8px; }}
    .panel {{ background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 18px; }}
    .two-up {{ display: grid; grid-template-columns: repeat(2, minmax(260px, 1fr)); gap: 20px; margin-bottom: 20px; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); font-size: 0.92rem; }}
    th {{ color: var(--muted); font-weight: 600; }}
    .empty {{ color: var(--muted); font-style: italic; }}
    .tabs {{ display: flex; gap: 8px; border-bottom: 1px solid var(--border); margin-bottom: 20px; }}
    .tab-button {{ border: 0; border-bottom: 3px solid transparent; background: transparent; padding: 12px 16px; color: var(--muted); font-size: 1rem; cursor: pointer; }}
    .tab-button[aria-selected="true"] {{ color: var(--accent); border-bottom-color: var(--accent); font-weight: 700; }}
    .tab-panel[hidden] {{ display: none; }}
    .chart-grid {{ display: grid; grid-template-columns: repeat(2, minmax(280px, 1fr)); gap: 20px; margin-bottom: 20px; }}
    .map-note {{ color: var(--muted); margin: 0 0 12px; line-height: 1.5; }}
    .listing-details {{ padding: 8px 0; min-width: 220px; line-height: 1.6; }}
    .table-wrap {{ overflow-x: auto; }}
    .listing-table {{ min-width: 1100px; }}
    .listing-table details {{ min-width: 100px; }}
    @media (max-width: 900px) {{ .two-up, .chart-grid {{ grid-template-columns: 1fr; }} body {{ padding: 14px; }} }}
  </style>
  <script>{get_plotlyjs()}</script>
</head>
<body>
  <div class="container">
    <h1>Housing Monitor Dashboard</h1>
    <div class="subtitle">Normalized metrics from parsed property alerts. Alerts: {summary['alert_count']}; unique listings: {summary['total_listings']}</div>

    <div class="tabs" role="tablist" aria-label="Dashboard views">
      <button class="tab-button" id="overview-tab" role="tab" aria-controls="overview-panel" aria-selected="true">Overview</button>
      <button class="tab-button" id="listings-tab" role="tab" aria-controls="listings-panel" aria-selected="false">All listings ({summary['total_listings']})</button>
    </div>

    <section class="tab-panel" id="overview-panel" role="tabpanel" aria-labelledby="overview-tab">
    <div class="cards">
      <div class="card"><small>Parsed alerts</small><strong>{summary['alert_count']}</strong></div>
      <div class="card"><small>Unique listings</small><strong>{summary['total_listings']}</strong></div>
      <div class="card"><small>Avg. price</small><strong>{summary['average_price_chf'] if summary['average_price_chf'] is not None else 'n/a'}</strong></div>
      <div class="card"><small>Median price</small><strong>{summary['median_price_chf'] if summary['median_price_chf'] is not None else 'n/a'}</strong></div>
      <div class="card"><small>Avg. rooms</small><strong>{summary['average_rooms'] if summary['average_rooms'] is not None else 'n/a'}</strong></div>
      <div class="card"><small>Avg. m²</small><strong>{summary['average_surface_m2'] if summary['average_surface_m2'] is not None else 'n/a'}</strong></div>
      <div class="card"><small>CHF / m²</small><strong>{summary['price_per_m2'] if summary['price_per_m2'] is not None else 'n/a'}</strong></div>
      <div class="card"><small>Source mix</small><strong>{len(summary['by_source'])}</strong></div>
    </div>

    <div class="chart-grid">
      <div class="panel"><h2>Price vs. surface</h2>{price_surface_chart}</div>
      <div class="panel"><h2>Price vs. rooms</h2>{price_rooms_chart}</div>
      <div class="panel"><h2>Price per m² vs. surface</h2>{sqm_surface_chart}</div>
      <div class="panel">
      <h2>Vaud and nearby listings</h2>
      <p class="map-note">Approximate locations use offline postal-code area centroids calculated from swisstopo's Official index of cities and towns (ch.swisstopo-vd.ortschaftenverzeichnis_plz); markers are spread slightly to avoid overlap. Listings without a supported NPA or exact coordinates are not shown. {len(map_data)} shown; {unlocated_count} listings have no mappable location.</p>
      {_map_chart(map_data)}
      </div>
    </div>

    <div class="two-up">
      <div class="panel">
        <h2>Price bands</h2>
        {price_chart}
      </div>
      <div class="panel">
        <h2>Room bands</h2>
        {room_chart}
      </div>
    </div>

    <div class="two-up">
      <div class="panel">
        <h2>Surface bands</h2>
        {surface_chart}
      </div>
    </div>
    </section>

    <section class="tab-panel" id="listings-panel" role="tabpanel" aria-labelledby="listings-tab" hidden>
      <div class="panel">
        <h2>All listings</h2>
        <div class="table-wrap"><table class="listing-table">
          <thead><tr><th>Title / link</th><th>Source</th><th>Address</th><th>NPA</th><th>Price</th><th>Rooms</th><th>Surface (m²)</th><th>Days since last seen</th><th>Details</th></tr></thead>
          <tbody>{''.join(rows) if rows else '<tr><td colspan="9">No listing data available.</td></tr>'}</tbody>
        </table></div>
      </div>
    </section>
  </div>
  <script>
    document.querySelectorAll('.tab-button').forEach(button => {{
      button.addEventListener('click', () => {{
        document.querySelectorAll('.tab-button').forEach(tab => tab.setAttribute('aria-selected', 'false'));
        document.querySelectorAll('.tab-panel').forEach(panel => panel.hidden = true);
        button.setAttribute('aria-selected', 'true');
        document.getElementById(button.getAttribute('aria-controls')).hidden = false;
      }});
    }});
  </script>
</body>
</html>
"""

    html_path.write_text(html, encoding="utf-8")
    return str(html_path), summary


__all__ = ["summarize_listings", "generate_dashboard"]
