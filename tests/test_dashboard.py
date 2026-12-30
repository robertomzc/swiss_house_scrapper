import json
import re
from datetime import datetime, timedelta, timezone

from plotly.offline import get_plotlyjs

from housing_monitor.dashboard import _distance_km, generate_dashboard, summarize_listings


def page_without_plotly_library(path):
    html = path.read_text(encoding="utf-8")
    assert get_plotlyjs() in html, "Plotly must be embedded so the page works offline"
    return html.replace(get_plotlyjs(), "")


def map_points(html):
    """Return the (latitude, longitude) pairs drawn on the map."""
    data = re.search(r'Plotly\.newPlot\(\s*"listing-map",\s*(\[.*?\]),\s*\{"template"', html, re.S).group(1)
    return [point for trace in json.loads(data) if trace["mode"] == "markers" for point in zip(trace["y"], trace["x"])]


def test_generate_dashboard_is_self_contained_and_includes_charts_map_and_listings(tmp_path):
    listings = {
        "one": {
            "url": "https://example.com/one",
            "source_site": "example",
            "title": "Lausanne apartment",
            "address": "1000 Lausanne 27",
            "rooms": 3.5,
            "surface_m2": 80,
            "is_active": True,
            "observations": [
                {"observed_at": "2026-10-01", "price": 800000, "kind": "new", "source": "example"}
            ],
        },
        "two": {
            "url": "https://example.com/two",
            "source_site": "example",
            "title": "Second apartment",
            "address": "Route de Lausanne",
            "rooms": 2,
            "surface_m2": 55,
            "is_active": False,
            "observations": [
                {"observed_at": "2026-10-02", "price": 550000, "kind": "new", "source": "example"}
            ],
        },
    }
    output = tmp_path / "dashboard.html"

    dashboard_path, summary = generate_dashboard(listings, str(output), new_emails=7)
    html = page_without_plotly_library(output)

    assert dashboard_path == str(output)
    assert summary["new_emails"] == 7
    assert "1 listings · 7 new emails" in html
    assert summary["total_listings"] == 1
    assert "price-surface-chart" in html
    assert "price-rooms-chart" in html
    assert "sqm-surface-chart" in html
    assert "plotly_click" in html
    assert "1 placed · 1 without location" in html
    assert "Approximate locations" in html
    assert "https://example.com/one" in html
    assert 'href="https://example.com/one"' in html
    assert "Second apartment" in html
    assert 'id="listings-panel"' in html
    assert "Price bands" in html
    assert "Room bands" in html
    assert "Surface bands" in html
    assert "Latest entry" not in html
    assert "Recent listings" not in html
    assert "<h2>Highlights</h2>" not in html
    assert "<span>Sources</span><strong>1</strong>" in html
    assert not re.search(r"<script\b[^>]*\bsrc\s*=", html, re.IGNORECASE)
    assert not re.search(r"<link\b[^>]*\bhref\s*=", html, re.IGNORECASE)
    assert not re.search(r"<img\b[^>]*\bsrc\s*=", html, re.IGNORECASE)
    assert not re.search(r"@import|url\(\s*['\"]?https?://|fetch\((?!'/(gone|favourites)')|XMLHttpRequest", html, re.IGNORECASE)
    assert "maplibre" not in html.lower()
    assert "openfreemap" not in html.lower()
    assert "Land (m²)</button>" not in html
    assert "Year built</button>" not in html
    assert '<td data-sort="800000.0">800,000</td>' in html
    assert "Listing URL:" not in html
    assert "Current price:" in html
    assert "800,000 CHF" in html
    assert "<strong>Postal code:</strong> 1000" in html
    assert 'class="sort-button">NPA</button>' in html
    assert '<td data-sort="1000.0">1000</td>' in html
    [(latitude, _)] = map_points(html)
    assert latitude > 46.53


def test_dashboard_escapes_listing_content_in_html_and_inline_data(tmp_path):
    listing = {
        "url": "https://example.com/listing",
        "source_site": "example",
        "title": "Safe title",
        "address": "Lausanne </script><img src=x onerror=alert(1)>",
        "rooms": 2,
        "surface_m2": 50,
        "lat": 46.52,
        "lng": 6.63,
        "observations": [{"price": 500000}],
    }
    output = tmp_path / "dashboard.html"

    generate_dashboard([listing], str(output))
    html = page_without_plotly_library(output)

    assert "</script><img src=x" not in html
    assert "&lt;/script&gt;&lt;img" in html
    assert "Latitude:" in html
    assert "Longitude:" in html


def test_map_supports_other_lausanne_postcode_areas(tmp_path):
    output = tmp_path / "dashboard.html"

    generate_dashboard(
        [
            {
                "url": "https://example.com/lausanne-1015",
                "address": "1015 Lausanne",
                "observations": [{"price": 600000}],
            }
        ],
        str(output),
    )
    html = page_without_plotly_library(output)

    assert "1 placed · 0 without location" in html
    [(latitude, _)] = map_points(html)
    assert latitude > 46.51


def test_map_includes_vaud_postcodes_outside_lausanne(tmp_path):
    output = tmp_path / "dashboard.html"

    generate_dashboard(
        [
            {
                "url": "https://example.com/vufflens",
                "address": "Grand-Rue, 1302 Vufflens-la-Ville",
                "npa": 1302,
                "observations": [{"price": 850000}],
            }
        ],
        str(output),
    )
    html = page_without_plotly_library(output)

    assert "1 placed · 0 without location" in html
    [(latitude, longitude)] = map_points(html)
    assert latitude > 46.56
    assert longitude < 6.55


def test_map_places_listings_that_only_name_a_known_town(tmp_path):
    output = tmp_path / "dashboard.html"

    generate_dashboard(
        [
            {"address": "Prilly", "commune": "Prilly"},
            {"address": "Lausanne (district)", "commune": "Lausanne"},
        ],
        str(output),
    )
    html = page_without_plotly_library(output)

    assert "1 placed · 1 without location" in html
    assert map_points(html) == [(46.544952, 6.600776)]


def test_summary_values_remain_available():
    summary = summarize_listings(
        [
            {"rooms": 2, "surface_m2": 50, "observations": [{"price": 500000}]},
            {"rooms": 4, "surface_m2": 100, "observations": [{"price": 1000000}]},
        ]
    )

    assert summary["average_price_chf"] == 750000
    assert summary["median_price_chf"] == 750000
    assert summary["average_rooms"] == 3
    assert summary["average_surface_m2"] == 75


def test_price_per_m2_uses_only_listings_with_both_values():
    summary = summarize_listings([
        {"price": 1000000, "surface_m2": None},
        {"price": 500000, "surface_m2": 100},
        {"price": None, "surface_m2": 50},
    ])

    assert summary["price_per_m2"] == 5000


def test_room_bands_do_not_overlap_and_are_shown_in_order(tmp_path):
    listings = [{"rooms": rooms} for rooms in (1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 7)]
    output = tmp_path / "dashboard.html"

    _, summary = generate_dashboard(listings, str(output))

    assert summary["room_bands"] == {"< 2": 1, "2 - 2.5": 2, "3 - 3.5": 2, "4 - 4.5": 2, "5+": 2}
    assert list(summary["price_bands"]) == ["< 500k", "500k - 1.0M", "1.0M - 1.5M", "> 1.5M"]


def test_price_falls_back_to_the_last_known_one():
    summary = summarize_listings([{"observations": [{"price": 900000}, {"price": None}]}])

    assert summary["average_price_chf"] == 900000


def test_days_since_last_seen_replaces_the_active_column(tmp_path):
    output = tmp_path / "dashboard.html"
    three_days_ago = datetime.now(timezone.utc) - timedelta(days=3, hours=1)

    generate_dashboard(
        [{"title": "Seen", "last_seen": three_days_ago.isoformat()}, {"title": "Unknown"}],
        str(output),
    )
    html = page_without_plotly_library(output)

    assert '<button type="button" class="sort-button">Days since last seen</button>' in html
    assert '<td class="days-since-seen" data-sort="3.0">3</td>' in html
    assert '<td class="days-since-seen" data-sort="">-</td>' in html
    assert "Active" not in html


def chart_distances(html):
    return json.loads(re.search(r"const chartDistances = (\{.*\});", html).group(1))


def test_distance_between_communes():
    lausanne, renens = (46.520032, 6.630497), (46.535285, 6.589667)

    assert _distance_km(lausanne, lausanne) == 0
    assert abs(_distance_km(lausanne, renens) - 3.55) < 0.02


def test_distance_charts_offer_every_commune_and_match_their_points(tmp_path):
    output = tmp_path / "dashboard.html"
    lausanne = {"lat": 46.520032, "lng": 6.630497}
    renens = {"lat": 46.535285, "lng": 6.589667}

    generate_dashboard(
        [
            {"title": "No price", "surface_m2": 50, **lausanne},
            {"title": "No surface", "price": 500000, **lausanne},
            {"title": "No location", "price": 600000, "surface_m2": 60},
            {"title": "Complete", "price": 700000, "surface_m2": 70, **renens},
        ],
        str(output),
    )
    html = page_without_plotly_library(output)
    distances = chart_distances(html)

    commune_select = re.search(r'<select id="distance-commune".*?</select>', html, re.S).group(0)
    assert commune_select.count("<option ") == 10
    assert '<option value="lausanne" selected>Lausanne</option>' in html
    assert '<option value="préverenges">Préverenges</option>' in html
    assert distances["price-distance-chart"]["lausanne"] == [0, 3.55]
    assert distances["price-distance-chart"]["renens"] == [3.55, 0]
    assert distances["sqm-distance-chart"]["renens"] == [0]
    for chart_id, by_commune in distances.items():
        data = re.search(rf'Plotly\.newPlot\(\s*"{chart_id}",\s*(\[.*?\]),\s*\{{"template"', html, re.S).group(1)
        [trace] = json.loads(data)
        assert trace["x"] == by_commune["lausanne"]
        assert len(by_commune) == 10


def test_distance_charts_without_located_listings(tmp_path):
    output = tmp_path / "dashboard.html"

    generate_dashboard([{"title": "No location", "price": 600000}], str(output))

    assert chart_distances(page_without_plotly_library(output)) == {}


def test_rows_and_chart_points_carry_the_key_used_to_mark_them_as_gone(tmp_path):
    output = tmp_path / "dashboard.html"
    listing = {
        "title": "Flat", "property_key": 'site|"><b>', "last_seen": "2026-12-01T00:00:00+00:00",
        "rooms": 3, "surface_m2": 80, "price": 900000,
    }

    generate_dashboard([listing, {"title": "No key"}], str(output))
    html = page_without_plotly_library(output)

    assert '<tr data-key="site|&quot;&gt;&lt;b&gt;" data-last-seen="2026-12-01T00:00:00+00:00" ' in html
    assert html.count('class="gone-button"') == 1
    assert html.count('class="star-button"') == 1
    assert 'id="filter-favourites"' in html
    assert '"favouriteMarker": {"symbol": "star"' in html
    assert '"><b>' not in html
    assert re.search(r'"ids":\["site\|', html)


def test_chart_points_carry_the_link_and_key_for_the_gone_dialog(tmp_path):
    output = tmp_path / "dashboard.html"
    listing = {"url": "https://example.com/1", "property_key": "site|1", "rooms": 3, "surface_m2": 80, "price": 900000}

    generate_dashboard([listing], str(output))
    html = page_without_plotly_library(output)

    [customdata] = set(re.findall(r'"customdata":(\[\[.*?\]\])', html))
    assert json.loads(customdata) == [["https://example.com/1", "site|1"]]
    assert '<dialog id="gone-dialog"' in html


def test_gone_listings_are_drawn_but_not_counted(tmp_path):
    output = tmp_path / "dashboard.html"
    listing = {"property_key": "site|1", "rooms": 3, "surface_m2": 80, "price": 900000}
    gone = {**listing, "property_key": "site|2", "price": 500000, "is_active": False}

    _, summary = generate_dashboard([listing, gone], str(output))
    html = page_without_plotly_library(output)

    assert (summary["total_listings"], summary["median_price_chf"]) == (1, 900000)
    assert html.count(" data-gone ") == 1
    assert re.search(r'"ids":\["site\|1","site\|2"\]', html)


def test_listing_table_can_be_sorted_and_filtered(tmp_path):
    output = tmp_path / "dashboard.html"

    generate_dashboard(
        [
            {"title": "Flat", "address": 'Rue "A", 1009 Pully', "commune": "Pully", "rooms": 3.5,
             "surface_m2": 80, "price": 1000000},
            {"title": "No surface", "price": 900000},
        ],
        str(output),
    )
    html = page_without_plotly_library(output)

    assert (
        'data-price="1000000.0" data-rooms="3.5" data-surface="80.0" data-sqm="12500.0"'
        ' data-place="rue &quot;a&quot;, 1009 pully pully 1009"'
    ) in html
    assert '<td data-sort="1000000.0">1,000,000</td>' in html
    assert '<td data-sort="12500.0">12,500</td>' in html
    assert 'data-surface="" data-sqm=""' in html
    assert html.count('<td data-sort="">-</td>') >= 2  # surface and CHF/m² of the second listing
    assert '<button type="button" class="sort-button">CHF/m²</button>' in html
    for filter_id in ("filter-max-price", "filter-min-rooms", "filter-min-surface", "filter-max-sqm", "filter-place"):
        assert f'id="{filter_id}"' in html


def test_custom_chart_offers_columns_and_carries_each_listing(tmp_path):
    listings = [
        {"source_site": "example", "commune": "Pully </script>", "rooms": 3, "surface_m2": 70, "year_built": "1990",
         "lat": 46.51, "lng": 6.66, "observations": [{"price": 900000}]},
        {"source_site": "other", "rooms": 2, "observations": [{"price": 500000}]},
    ]
    output = tmp_path / "dashboard.html"

    generate_dashboard(listings, str(output))
    html = page_without_plotly_library(output)

    for control in ("custom-x", "custom-y", "custom-color", "custom-shape", "custom-xlabel", "custom-ylabel"):
        assert f'id="{control}"' in html
    assert html.index('id="custom-chart"') < html.index("price-surface-chart")
    assert "</script>\"" not in html
    points = json.loads(re.search(r"const customPoints = (\[.*?\]);\n", html).group(1))
    assert points[0]["commune"] == "Pully &lt;/script&gt;"
    assert points[0]["yearBuilt"] == 1990
    assert points[0]["distance"] == points[0]["distances"]["lausanne"] > 0 and len(points[0]["distances"]) == 10
    assert html.index('id="distance-commune"') < html.index('id="custom-chart"')
    assert points[1]["source"] == "other" and "commune" not in points[1] and "distance" not in points[1]
