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


# Area centroids, except lakeside towns: their areas extend into the lake, so the town position is used.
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
    "1009": (46.512722, 6.659191),
    "1010": (46.537748, 6.655255),
    "1011": (46.5249, 6.6431),
    "1012": (46.527150, 6.656556),
    "1015": (46.5211, 6.5759),
    "1018": (46.5379, 6.6293),
    "1020": (46.535285, 6.589667),
    "1022": (46.528476, 6.575775),
    "1023": (46.556303, 6.577761),
    "1025": (46.512379, 6.560255),
    "1026": (46.534817, 6.538241),
    "1027": (46.529797, 6.518091),
    "1028": (46.515976, 6.527147),
    "1029": (46.566238, 6.561944),
    "1030": (46.553432, 6.550766),
    "1032": (46.565311, 6.602141),
    "1033": (46.582176, 6.595760),
    "1034": (46.604286, 6.585406),
    "1036": (46.591205, 6.567349),
    "1040": (46.646880, 6.630558),
    "1041": (46.630980, 6.680325),
    "1052": (46.559325, 6.638705),
    "1053": (46.586273, 6.657938),
    "1055": (46.598163, 6.691728),
    "1058": (46.617630, 6.712462),
    "1062": (46.653623, 6.739940),
    "1063": (46.671009, 6.737050),
    "1066": (46.550708, 6.668504),
    "1068": (46.534130, 6.683383),
    "1070": (46.494461, 6.777825),
    "1071": (46.484062, 6.778659),
    "1072": (46.538327, 6.763261),
    "1073": (46.546036, 6.722091),
    "1077": (46.573747, 6.780229),
    "1081": (46.581283, 6.730502),
    "1083": (46.587688, 6.765106),
    "1090": (46.521525, 6.705366),
    "1091": (46.505129, 6.724871),
    "1092": (46.526302, 6.686538),
    "1094": (46.508011, 6.673312),
    "1095": (46.504875, 6.687106),
    "1110": (46.513268, 6.494980),
    "1112": (46.530336, 6.496816),
    "1114": (46.555744, 6.470258),
    "1116": (46.574024, 6.453263),
    "1122": (46.555565, 6.509151),
    "1124": (46.586053, 6.511944),
    "1127": (46.549500, 6.448595),
    "1302": (46.575418, 6.537313),
    "1303": (46.600410, 6.540643),
    "1304": (46.613493, 6.496868),
    "1305": (46.612038, 6.530862),
    "1306": (46.628589, 6.549652),
    "1307": (46.631748, 6.524569),
    "1315": (46.654509, 6.504814),
    "1317": (46.671654, 6.536748),
    "1377": (46.646629, 6.571374),
    "1510": (46.668096, 6.790222),
    "1608": (46.577559, 6.847400),
    "1610": (46.571022, 6.825881),
    "1615": (46.528903, 6.848123),
    "1673": (46.607146, 6.816060),
    "1699": (46.591221, 6.853760),
    "1803": (46.477989, 6.830035),
}

# Used when an alert names the town but gives no postcode.
_COMMUNE_POSTCODES = {
    "belmont-sur-lausanne": "1092",
    "denges": "1026",
    "epalinges": "1066",
    "lausanne": "1003",
    "le mont-sur-lausanne": "1052",
    "prilly": "1008",
    "pully": "1009",
    "préverenges": "1028",
    "renens": "1020",
    "villars-ste-croix": "1029",
}

_DEFAULT_COMMUNE = "lausanne"

# Distance chart id -> the point value on its vertical axis.
_DISTANCE_CHARTS = {"price-distance-chart": "price", "sqm-distance-chart": "pricePerM2"}

# Rough background sketch for the map, as (longitude, latitude), simplified from swisstopo and BAFU outlines.
# North shore of Lake Geneva, west to east.
_LAKE_SHORE = (
    (6.4203, 46.4682), (6.4383, 46.471), (6.4483, 46.4737), (6.4548, 46.4788), (6.4622, 46.4786),
    (6.4609, 46.4817), (6.4628, 46.4863), (6.4694, 46.4908), (6.4768, 46.4907), (6.4819, 46.4919),
    (6.4826, 46.4971), (6.4864, 46.5013), (6.4883, 46.5012), (6.4874, 46.5023), (6.4897, 46.5024),
    (6.489, 46.501), (6.4901, 46.5027), (6.4942, 46.5035), (6.4943, 46.5048), (6.4956, 46.5042),
    (6.5007, 46.5085), (6.502, 46.5128), (6.5076, 46.5158), (6.5131, 46.5149), (6.5133, 46.5166),
    (6.5133, 46.5151), (6.5165, 46.5161), (6.5236, 46.5145), (6.536, 46.5078), (6.5392, 46.5072),
    (6.5394, 46.5081), (6.5398, 46.5075), (6.5461, 46.5083), (6.5561, 46.5075), (6.5614, 46.5085),
    (6.5652, 46.5121), (6.5728, 46.5133), (6.5779, 46.5174), (6.5828, 46.5183), (6.5871, 46.5171),
    (6.5903, 46.5185), (6.5952, 46.5168), (6.6018, 46.5119), (6.605, 46.5111), (6.6049, 46.5125),
    (6.6078, 46.5126), (6.608, 46.5117), (6.6149, 46.5103), (6.618, 46.5076), (6.6173, 46.5083),
    (6.6185, 46.5091), (6.6211, 46.5071), (6.6235, 46.5078), (6.626, 46.5061), (6.6258, 46.5047),
    (6.6264, 46.506), (6.6275, 46.5045), (6.629, 46.5052), (6.6282, 46.5065), (6.6321, 46.5072),
    (6.6435, 46.5046), (6.6461, 46.5057), (6.6552, 46.5052), (6.6583, 46.506), (6.6625, 46.5052),
    (6.6642, 46.5059), (6.6675, 46.5039), (6.6772, 46.5042), (6.6841, 46.5012), (6.688, 46.5016),
    (6.692, 46.4997), (6.7006, 46.4981), (6.7217, 46.4865), (6.7303, 46.4866), (6.7341, 46.489),
    (6.7439, 46.4894), (6.7517, 46.4862), (6.7608, 46.4801), (6.7781, 46.474), (6.7833, 46.4735),
    (6.7889, 46.4744), (6.8009, 46.4713), (6.8091, 46.4706), (6.8078, 46.4701), (6.8086, 46.4691),
    (6.8108, 46.4703), (6.8199, 46.4697), (6.8228, 46.4677), (6.8315, 46.468), (6.8348, 46.4641),
    (6.8353, 46.4607), (6.8408, 46.4587), (6.8517, 46.4571), (6.8546, 46.4523), (6.8584, 46.4503),
    (6.86, 46.447), (6.8652, 46.4485), (6.8695, 46.4476), (6.8732, 46.448), (6.8771, 46.4462),
    (6.879, 46.4429), (6.8822, 46.4412), (6.8849, 46.4423), (6.8862, 46.4413), (6.8848, 46.4409),
    (6.8863, 46.4413), (6.8886, 46.4401),
)
# Lausanne commune; its lake part is hidden under the lake.
_LAUSANNE_OUTLINE = (
    (6.6603, 46.6026), (6.6653, 46.6018), (6.6683, 46.5972), (6.6726, 46.5978), (6.6736, 46.5944),
    (6.6811, 46.5961), (6.682, 46.5916), (6.6863, 46.5904), (6.7002, 46.5811), (6.7208, 46.5804),
    (6.7172, 46.5713), (6.713, 46.5661), (6.7103, 46.5653), (6.7038, 46.5522), (6.7002, 46.5501),
    (6.6982, 46.5426), (6.6913, 46.5446), (6.685, 46.5379), (6.6793, 46.5365), (6.6773, 46.5341),
    (6.6708, 46.5329), (6.6686, 46.5264), (6.6645, 46.5263), (6.659, 46.52), (6.6542, 46.5181),
    (6.6537, 46.5133), (6.6451, 46.5127), (6.6394, 46.5104), (6.642, 46.5059), (6.6406, 46.4549),
    (6.5851, 46.4556), (6.5867, 46.5174), (6.5842, 46.5208), (6.5869, 46.5209), (6.5869, 46.5257),
    (6.5894, 46.5276), (6.5994, 46.5233), (6.6038, 46.525), (6.6038, 46.5288), (6.6075, 46.5285),
    (6.6074, 46.5315), (6.6129, 46.5354), (6.6102, 46.5398), (6.6117, 46.5402), (6.6123, 46.5501),
    (6.6145, 46.549), (6.6199, 46.5511), (6.6225, 46.5456), (6.6254, 46.5443), (6.6255, 46.5412),
    (6.6276, 46.5412), (6.6289, 46.5388), (6.6314, 46.5415), (6.6367, 46.5416), (6.6468, 46.5467),
    (6.6557, 46.5419), (6.658, 46.5427), (6.6582, 46.5417), (6.6743, 46.538), (6.678, 46.5445),
    (6.6848, 46.549), (6.6866, 46.554), (6.6856, 46.5562), (6.6812, 46.5556), (6.6794, 46.5567),
    (6.6783, 46.5558), (6.6696, 46.5608), (6.6708, 46.5645), (6.6738, 46.5654), (6.6691, 46.5668),
    (6.6618, 46.5632), (6.6611, 46.5602), (6.6571, 46.5616), (6.6599, 46.567), (6.6595, 46.5746),
    (6.6572, 46.5745), (6.653, 46.587), (6.6464, 46.5903), (6.6531, 46.594), (6.6562, 46.5939),
    (6.6596, 46.5957), (6.6574, 46.5992), (6.6603, 46.6026),
)
_MAP_TOWNS = {
    "Lausanne": (6.6323, 46.5197),
    "Renens": (6.5897, 46.5353),
    "Prilly": (6.6008, 46.5450),
    "Pully": (6.6592, 46.5127),
    "Lutry": (6.6871, 46.5049),
    "Epalinges": (6.6685, 46.5507),
    "Le Mont": (6.6387, 46.5593),
    "Bussigny": (6.5504, 46.5534),
    "St-Sulpice": (6.5603, 46.5124),
    "Morges": (6.4950, 46.5133),
}

_FONT = 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
_ACCENT = "#2f6f5e"
# Low to high: green, sand, rust.
_COLORSCALE = [[0, _ACCENT], [0.5, "#e9c46a"], [1, "#c2410c"]]
# Shared by every chart, the custom one included.
_GONE_MARKER = {"symbol": "circle-open", "color": "#a8a29e", "size": 10, "line": {"width": 2}}
_FAVOURITE_MARKER = {"symbol": "star", "color": "#d97706", "size": 16, "line": {"color": "white", "width": 1}}
_PLOT_LAYOUT = {
    "font": {"family": _FONT, "size": 12, "color": "#78716c"},
    "paper_bgcolor": "rgba(0,0,0,0)",
    "plot_bgcolor": "rgba(0,0,0,0)",
    "margin": {"l": 56, "r": 12, "t": 8, "b": 44},
    "xaxis": {"gridcolor": "#f0eeea", "linecolor": "#e7e4df", "zeroline": False},
    "yaxis": {"gridcolor": "#f0eeea", "linecolor": "#e7e4df", "zeroline": False},
    "hoverlabel": {"bgcolor": "white", "bordercolor": "#e7e4df", "font": {"family": _FONT, "color": "#1c1917"}},
    "modebar": {"bgcolor": "rgba(0,0,0,0)", "color": "#a8a29e", "activecolor": _ACCENT},
}

_STYLE = """
:root {
  --bg: #faf9f7; --surface: #fff; --subtle: #f4f2ee; --border: #ebe8e3; --border-strong: #d9d5ce;
  --text: #1c1917; --muted: #78716c; --accent: #2f6f5e; --ring: rgba(47, 111, 94, .18);
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font-size: 15px; line-height: 1.5; -webkit-font-smoothing: antialiased; }
.container { max-width: 1200px; margin: 0 auto; padding: 32px 24px 64px; }
header { display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-end; justify-content: space-between; margin-bottom: 24px; }
h1 { font-size: 1.5rem; font-weight: 600; letter-spacing: -.01em; margin: 0; }
h2 { font-size: .9rem; font-weight: 600; margin: 0 0 4px; }
.muted { color: var(--muted); font-size: .85rem; margin: 0; }
.tabs { display: inline-flex; gap: 2px; padding: 3px; background: var(--subtle); border-radius: 10px; }
.tab-button { font: inherit; font-size: .875rem; border: 0; background: none; color: var(--muted); padding: 6px 14px; border-radius: 8px; cursor: pointer; }
.tab-button[aria-selected="true"] { background: var(--surface); color: var(--text); box-shadow: 0 1px 2px rgba(28, 25, 23, .08); }
.tab-button .count { margin-left: 4px; color: var(--muted); font-variant-numeric: tabular-nums; }
.tab-panel[hidden] { display: none; }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 20px; }
.stat, .panel { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; }
.stat { padding: 14px 16px; }
.stat span { display: block; color: var(--muted); font-size: .8rem; }
.stat strong { display: block; margin-top: 2px; font-size: 1.35rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.stat small { color: var(--muted); font-size: .75rem; font-weight: 400; }
.panel { padding: 16px 18px 10px; min-width: 0; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
.grid.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.wide { margin-bottom: 16px; }
.toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 16px; color: var(--muted); font-size: .875rem; }
.controls { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 10px 12px; margin: 8px 0 12px; }
.field { display: flex; flex-direction: column; gap: 4px; color: var(--muted); font-size: .75rem; }
.check { display: inline-flex; align-items: center; gap: 8px; height: 34px; color: var(--muted); font-size: .875rem; }
.push { margin-left: auto; align-self: center; }
select, input[type="text"], input[type="number"], input[type="search"], button:not(.tab-button):not(.sort-button) {
  font: inherit; font-size: .875rem; color: var(--text); height: 34px; padding: 0 10px;
  background-color: var(--surface); border: 1px solid var(--border); border-radius: 8px;
  transition: border-color .15s, box-shadow .15s, background-color .15s;
}
select {
  appearance: none; padding-right: 30px; cursor: pointer;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%2378716c' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
  background-repeat: no-repeat; background-position: right 10px center;
}
input[type="number"] { width: 7.5rem; }
input[type="text"] { width: 11rem; }
select:hover, input:hover { border-color: var(--border-strong); }
button:not(.tab-button):not(.sort-button) { cursor: pointer; }
button:not(.tab-button):not(.sort-button):hover { background-color: var(--subtle); }
button:disabled { opacity: .45; pointer-events: none; }
select:focus-visible, input:focus-visible, button:focus-visible { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--ring); }
input[type="checkbox"] { accent-color: var(--accent); width: 15px; height: 15px; margin: 0; }
.empty { color: var(--muted); font-size: .875rem; padding: 24px 0; }
.table-wrap { overflow-x: auto; margin: 0 -18px; }
.listing-table { width: 100%; min-width: 1100px; border-collapse: collapse; font-size: .85rem; }
.listing-table th, .listing-table td { text-align: left; vertical-align: top; padding: 10px 12px; border-top: 1px solid var(--border); }
.listing-table th:first-child, .listing-table td:first-child { padding-left: 18px; }
.listing-table th { border-top: 0; color: var(--muted); font-size: .8rem; font-weight: 500; white-space: nowrap; }
.listing-table td { font-variant-numeric: tabular-nums; }
.listing-table tbody tr:hover { background: #fcfbf9; }
.listing-table a { color: var(--text); font-weight: 500; text-decoration: none; }
.listing-table a:hover { color: var(--accent); text-decoration: underline; }
.sort-button { all: unset; cursor: pointer; }
.sort-button:hover { color: var(--text); }
.sort-button:focus-visible { outline: 2px solid var(--accent); border-radius: 4px; }
th[aria-sort="ascending"] .sort-button::after { content: " ↑"; }
th[aria-sort="descending"] .sort-button::after { content: " ↓"; }
details summary { color: var(--muted); cursor: pointer; }
details[open] summary { color: var(--text); }
.listing-details { min-width: 240px; padding-top: 6px; color: var(--muted); line-height: 1.6; }
.listing-details strong { color: var(--text); font-weight: 500; }
.listing-table .gone-button, .listing-table .star-button { height: 28px; font-size: .8rem; }
.star-button[aria-pressed="true"] { color: #d97706; }
.listing-table tr.gone td { opacity: .45; }
.listing-table tr.gone td:last-child { opacity: 1; }
dialog { max-width: 420px; padding: 20px; color: var(--text); background: var(--surface); border: 1px solid var(--border); border-radius: 12px; }
@media (max-width: 860px) {
  .grid, .grid.three { grid-template-columns: 1fr; }
  .container { padding: 20px 14px 48px; }
}
"""

_OPEN_LISTING_ON_CLICK = """
document.getElementById('{plot_id}').on('plotly_click', event => openListing(event));
"""

_GONE_LISTINGS_SCRIPT = """
const goneStorageKey = 'housing-monitor-gone-listings';
const listingRows = [...document.querySelectorAll('tr[data-key]')];
const hideGone = document.getElementById('hide-gone');
const originalY = new Map();
// The user's clicks: the time of a mark, or null for an undo.
let goneChanges = {};
try {
  goneChanges = JSON.parse(localStorage.getItem(goneStorageKey)) || {};
} catch (error) {
  console.warn('Could not read the gone listings', error);
}
// Listings already gone at the last pipeline run, then the clicks on top.
// ponytail: an undo stored here also beats a newer mark made in another browser; store its date if that happens.
const goneListings = {
  ...Object.fromEntries(listingRows.filter(row => 'gone' in row.dataset).map(row => [row.dataset.key, row.dataset.lastSeen])),
  ...goneChanges,
};
const exportableGone = () => Object.fromEntries(Object.entries(goneListings).filter(([, markedAt]) => markedAt !== null));

// An alert received after the mark means the listing is back.
const isGone = row => Boolean(goneListings[row.dataset.key])
  && !(Date.parse(row.dataset.lastSeen) > Date.parse(goneListings[row.dataset.key]));

function applyMarks() {
  const goneKeys = new Set(listingRows.filter(isGone).map(row => row.dataset.key));
  listingRows.forEach(row => {
    const gone = goneKeys.has(row.dataset.key);
    row.classList.toggle('gone', gone);
    row.querySelector('.gone-button').textContent = gone ? 'Undo' : 'Gone';
  });
  updateRowVisibility();
  renderCustomChart();
  document.getElementById('gone-count').textContent = goneKeys.size;
  document.getElementById('export-gone').disabled = !Object.keys(exportableGone()).length;

  // Gone and favourite points leave their trace and are drawn again, as grey circles or stars, in extra ones.
  const starredKeys = new Set(listingRows.filter(row => row.classList.contains('favourite')).map(row => row.dataset.key));
  document.querySelectorAll('.js-plotly-plot').forEach(chart => {
    const overlays = chart.data.map((_, index) => index).filter(index => ['gone', 'favourite'].includes(chart.data[index].meta));
    if (overlays.length) Plotly.deleteTraces(chart, overlays);
    const traces = chart.data.map((_, index) => index).filter(index => chart.data[index].ids);
    if (!traces.length) return;
    if (!originalY.has(chart)) originalY.set(chart, chart.data.map(trace => trace.y));
    const gone = {x: [], y: [], customdata: [], text: []};
    const favourite = {x: [], y: [], customdata: [], text: []};
    const y = traces.map(index => originalY.get(chart)[index].map((value, point) => {
      const trace = chart.data[index];
      const key = trace.ids[point];
      const overlay = goneKeys.has(key) ? gone : starredKeys.has(key) ? favourite : null;
      if (!overlay) return value;
      overlay.x.push(trace.x[point]);
      overlay.y.push(value);
      overlay.customdata.push(trace.customdata[point]);
      overlay.text.push(trace.text[point]);
      return null;
    }));
    Plotly.restyle(chart, {y}, traces);
    const extra = [];
    if (!hideGone.checked && gone.x.length) extra.push({...gone, meta: 'gone', marker: chartTheme.goneMarker});
    if (favourite.x.length) extra.push({...favourite, meta: 'favourite', marker: chartTheme.favouriteMarker});
    if (extra.length) {
      Plotly.addTraces(chart, extra.map(trace => ({...trace, type: 'scatter', mode: 'markers', hovertemplate: '%{text}<extra></extra>'})));
    }
  });
}

async function toggleGone(row) {
  const key = row.dataset.key;
  const markedAt = isGone(row) ? null : new Date().toISOString();
  if (location.protocol !== 'file:') {
    try {
      const response = await fetch('/gone', {method: 'POST', body: JSON.stringify({key, marked_at: markedAt})});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
    } catch (error) {
      alert(`The change was not saved (${error.message}). Check the terminal running housing-dashboard.`);
      return;
    }
  }
  goneListings[key] = goneChanges[key] = markedAt;
  try {
    localStorage.setItem(goneStorageKey, JSON.stringify(goneChanges));
  } catch (error) {
    alert('This browser could not save the change. Export the gone listings before closing the page.');
  }
  applyMarks();
}
listingRows.forEach(row => row.querySelector('.gone-button').addEventListener('click', () => toggleGone(row)));

const goneDialog = document.getElementById('gone-dialog');
let dialogRow = null;
function openListing(event) {
  const [url, key] = event.points[0].customdata ?? [];
  if (!url) return;
  window.open(url, '_blank', 'noopener');
  dialogRow = listingRows.find(row => row.dataset.key === key);
  if (!dialogRow || isGone(dialogRow) || goneDialog.open) return;
  const [, title, , address, , price] = [...dialogRow.cells].map(cell => cell.textContent.trim());
  document.getElementById('dialog-favourite').textContent = dialogRow.classList.contains('favourite') ? 'Remove favourite' : 'Add to favourites';
  document.getElementById('gone-dialog-listing').textContent = `${title} · ${address} · ${price === '-' ? 'no price' : `${price} CHF`}`;
  goneDialog.returnValue = '';  // Esc keeps the previous answer otherwise
  goneDialog.showModal();
}
goneDialog.addEventListener('close', () => {
  if (goneDialog.returnValue === 'gone') toggleGone(dialogRow);
  if (goneDialog.returnValue === 'favourite') toggleFavourite(dialogRow.dataset.key);
});
hideGone.addEventListener('change', applyMarks);
document.getElementById('export-gone').addEventListener('click', () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(exportableGone(), null, 2)], {type: 'application/json'}));
  link.download = 'gone_listings.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
applyMarks();
"""

_FAVOURITES_SCRIPT = """
const favouriteKeys = new Set();
const canSaveFavourites = location.protocol !== 'file:';

function applyFavourites() {
  listingRows.forEach(row => {
    const starred = favouriteKeys.has(row.dataset.key);
    row.classList.toggle('favourite', starred);
    const button = row.querySelector('.star-button');
    button.textContent = starred ? '★' : '☆';
    button.setAttribute('aria-pressed', String(starred));
  });
  document.getElementById('favourite-count').textContent = listingRows.filter(row => row.classList.contains('favourite')).length;
  applyMarks();
}

async function toggleFavourite(key) {
  const starred = !favouriteKeys.has(key);
  try {
    const response = await fetch('/favourites', {method: 'POST', body: JSON.stringify({key, starred})});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
  } catch (error) {
    alert(`The favourite was not saved (${error.message}). Check the terminal running housing-dashboard.`);
    return;
  }
  starred ? favouriteKeys.add(key) : favouriteKeys.delete(key);
  applyFavourites();
}

listingRows.forEach(row => {
  const button = row.querySelector('.star-button');
  button.addEventListener('click', () => toggleFavourite(row.dataset.key));
  button.disabled = !canSaveFavourites;
});
document.getElementById('dialog-favourite').disabled = !canSaveFavourites;
// Read at each load: stars are saved by housing-dashboard, not in this page.
if (canSaveFavourites) {
  fetch('/favourites')
    .then(response => response.ok ? response.json() : Promise.reject(new Error(`HTTP ${response.status}`)))
    .then(saved => { Object.keys(saved).forEach(key => favouriteKeys.add(key)); applyFavourites(); })
    .catch(error => alert(`The favourites could not be loaded (${error.message}).`));
}
"""

_LISTING_TABLE_SCRIPT = """
const filterableRows = [...document.querySelectorAll('.listing-table tbody tr[data-place]')];
const rangeFilters = [
  ['filter-max-price', 'price', (value, limit) => value <= limit],
  ['filter-min-rooms', 'rooms', (value, limit) => value >= limit],
  ['filter-min-surface', 'surface', (value, limit) => value >= limit],
  ['filter-max-sqm', 'sqm', (value, limit) => value <= limit],
].map(([id, field, test]) => ({input: document.getElementById(id), field, test}));
const placeFilter = document.getElementById('filter-place');
const favouritesOnly = document.getElementById('filter-favourites');

// ponytail: a listing without the filtered value is hidden; show it instead if that hides too much.
const matchesFilters = row => rangeFilters.every(({input, field, test}) =>
    input.value === '' || (row.dataset[field] !== '' && test(Number(row.dataset[field]), Number(input.value))))
  && row.dataset.place.includes(placeFilter.value.trim().toLowerCase())
  && (!favouritesOnly.checked || row.classList.contains('favourite'));

// Charts and the map are not filtered; the gone-listings redraw could do it if needed.
function updateRowVisibility() {
  const hideGoneRows = document.getElementById('hide-gone').checked;
  filterableRows.forEach(row => {
    row.hidden = (row.classList.contains('gone') && hideGoneRows) || !matchesFilters(row);
  });
  document.getElementById('shown-count').textContent = filterableRows.filter(row => !row.hidden).length;
}

[...rangeFilters.map(filter => filter.input), placeFilter, favouritesOnly].forEach(input => input.addEventListener('input', updateRowVisibility));
document.getElementById('reset-filters').addEventListener('click', () => {
  [...rangeFilters.map(filter => filter.input), placeFilter].forEach(input => input.value = '');
  favouritesOnly.checked = false;
  updateRowVisibility();
});

const tableBody = document.querySelector('.listing-table tbody');
document.querySelectorAll('.listing-table .sort-button').forEach(button => button.addEventListener('click', () => {
  const header = button.closest('th');
  const direction = header.getAttribute('aria-sort') === 'ascending' ? 'descending' : 'ascending';
  document.querySelectorAll('.listing-table th[aria-sort]').forEach(th => th.removeAttribute('aria-sort'));
  header.setAttribute('aria-sort', direction);
  const sign = direction === 'ascending' ? 1 : -1;
  const sortKey = row => {
    const cell = row.cells[header.cellIndex];
    if (cell.dataset.sort !== undefined) return cell.dataset.sort === '' ? null : Number(cell.dataset.sort);
    const text = cell.textContent.trim();
    return text === '' || text === '-' ? null : text;
  };
  const rows = [...tableBody.rows].map(row => [sortKey(row), row]);
  rows.sort(([first], [second]) => {
    if (first === null || second === null) return (first === null) - (second === null);  // unknown last
    return sign * (typeof first === 'number' ? first - second : first.localeCompare(second, undefined, {numeric: true}));
  });
  tableBody.append(...rows.map(([, row]) => row));
}));
"""

_CUSTOM_CHART_SCRIPT = """
const customField = name => document.getElementById(`custom-${name}`);
const customChart = customField('chart');
const customSymbols = ['circle', 'square', 'diamond', 'triangle-up', 'cross', 'x', 'star', 'hexagon', 'triangle-down', 'pentagon'];
// Okabe-Ito, readable with colour blindness; categories beyond it reuse colours.
const customPalette = ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#CC79A7', '#56B4E9', '#F0E442', '#000000'];
// Sorted over all listings, so a category keeps its colour and shape whatever is hidden.
const categoriesOf = key => [...new Set(customPoints.map(point => point[key] ?? 'unknown'))].sort();
const pick = (list, values, value) => list[values.indexOf(value) % list.length];

function renderCustomChart() {
  const [x, y, color, shape] = ['x', 'y', 'color', 'shape'].map(name => customField(name).value);
  const colorByNumber = customNumericColumns.includes(color);
  const goneKeys = new Set([...document.querySelectorAll('tr.gone')].map(row => row.dataset.key));
  const drawn = customPoints.filter(point => point[x] != null && point[y] != null);
  const starredKeys = new Set([...document.querySelectorAll('tr.favourite')].map(row => row.dataset.key));
  const points = drawn.filter(point => !goneKeys.has(point.key) && !starredKeys.has(point.key));
  const gonePoints = document.getElementById('hide-gone').checked ? [] : drawn.filter(point => goneKeys.has(point.key));
  const starredPoints = drawn.filter(point => !goneKeys.has(point.key) && starredKeys.has(point.key));
  const colors = color && !colorByNumber ? categoriesOf(color) : [];
  const shapes = shape ? categoriesOf(shape) : [];
  const colorValues = colorByNumber ? points.map(point => point[color]).filter(value => value != null) : [];

  // One trace per colour and shape category, so the legend names both.
  const groups = new Map();
  points.forEach(point => {
    const colorCategory = colors.length ? point[color] ?? 'unknown' : null;
    const shapeCategory = shape ? point[shape] ?? 'unknown' : null;
    const name = [colorCategory, shapeCategory].filter(value => value !== null).join(' · ');
    if (!groups.has(name)) groups.set(name, {name, colorCategory, shapeCategory, points: []});
    groups.get(name).points.push(point);
  });
  const traces = [...groups.values()]
    .sort((first, second) => first.name.localeCompare(second.name, undefined, {numeric: true}))
    .map((group, index) => ({
      type: 'scatter', mode: 'markers', name: group.name, showlegend: group.name !== '',
      x: group.points.map(point => point[x]),
      y: group.points.map(point => point[y]),
      customdata: group.points.map(point => [point.url, point.key]),
      text: group.points.map(point => point.tooltip),
      hovertemplate: '%{text}<extra></extra>',
      marker: {
        size: 10, opacity: 0.8, line: {color: 'white', width: 1},
        symbol: group.shapeCategory === null ? 'circle' : pick(customSymbols, shapes, group.shapeCategory),
        ...(colorByNumber ? {
          color: group.points.map(point => point[color]),
          colorscale: chartTheme.colorscale,
          cmin: Math.min(...colorValues), cmax: Math.max(...colorValues), showscale: index === 0,
          colorbar: {title: {text: customField('color').selectedOptions[0].text}},
        } : {color: group.colorCategory === null ? chartTheme.accent : pick(customPalette, colors, group.colorCategory)}),
      },
    }));
  const markedTrace = (name, marked, marker) => ({
    type: 'scatter', mode: 'markers', name, showlegend: true,
    x: marked.map(point => point[x]),
    y: marked.map(point => point[y]),
    customdata: marked.map(point => [point.url, point.key]),
    text: marked.map(point => point.tooltip),
    hovertemplate: '%{text}<extra></extra>',
    marker,
  });
  if (gonePoints.length) traces.push(markedTrace('Gone', gonePoints, chartTheme.goneMarker));
  if (starredPoints.length) traces.push(markedTrace('Favourites', starredPoints, chartTheme.favouriteMarker));
  const layout = chartTheme.layout;
  Plotly.react(customChart, traces, {
    ...layout, height: 440, hovermode: 'closest', margin: {...layout.margin, t: 36},
    xaxis: {...layout.xaxis, title: {text: customField('xlabel').value}},
    yaxis: {...layout.yaxis, title: {text: customField('ylabel').value}},
    legend: {orientation: 'h', y: 1.02, yanchor: 'bottom'},
  }, {displaylogo: false, responsive: true});
  if (!customChart.dataset.clickBound) {
    customChart.dataset.clickBound = 'true';
    customChart.on('plotly_click', openListing);
  }
}

['x', 'y'].forEach(axis => customField(axis).addEventListener('change', () => {
  customField(`${axis}label`).value = customField(axis).selectedOptions[0].text;
}));
['x', 'y', 'color', 'shape'].forEach(name => customField(name).addEventListener('change', renderCustomChart));
['xlabel', 'ylabel'].forEach(name => customField(name).addEventListener('input', renderCustomChart));
"""

# Columns the custom chart can use, as (point key, label).
_CUSTOM_NUMERIC_COLUMNS = (
    ("price", "Price (CHF)"),
    ("surface", "Surface (m²)"),
    ("rooms", "Rooms"),
    ("pricePerM2", "Price per m² (CHF)"),
    ("distance", "Distance (km)"),
    ("daysSinceSeen", "Days since last seen"),
    ("yearBuilt", "Year built"),
    ("land", "Land (m²)"),
)
_CUSTOM_CATEGORY_COLUMNS = (
    ("source", "Source"),
    ("listing_type", "Listing type"),
    ("commune", "Commune"),
    ("canton", "Canton"),
    ("npa", "Postal code"),
)

_SORTABLE_COLUMNS = ("Title / link", "Source", "Address", "NPA", "Price", "Rooms", "Surface (m²)", "CHF/m²", "Days since last seen")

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
    # "Lausanne (district)" is a whole region, not the town.
    if explicit_postcode is None and "(district)" not in candidates[0].lower():
        return _COMMUNE_POSTCODES.get(candidates[2].strip().lower())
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
    radius = 0.0003 * math.sqrt(index % 100)  # up to about 330 m
    latitude += math.sin(angle) * radius
    longitude += math.cos(angle) * radius / math.cos(math.radians(latitude))
    return latitude, longitude, f"Approximate center of postal code {postcode}"


def _distance_km(start: tuple[float, float], end: tuple[float, float]) -> float:
    """Return the straight-line (great-circle) distance between two (latitude, longitude) pairs."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*start, *end))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def _distance_to_commune(point: dict[str, Any], commune: str) -> float:
    center = _POSTCODE_CENTERS[_COMMUNE_POSTCODES[commune]]
    return round(_distance_km(center, (point["lat"], point["lng"])), 2)


def _chart_distances(points: list[dict[str, Any]]) -> dict[str, dict[str, list[float]]]:
    """Return the distances to every commune, in the order each distance chart draws its points."""
    distances = {}
    for chart_id, y_key in _DISTANCE_CHARTS.items():
        drawn = [point for point in points if point[y_key] is not None]
        if drawn:
            distances[chart_id] = {
                commune: [_distance_to_commune(point, commune) for point in drawn] for commune in _COMMUNE_POSTCODES
            }
    return distances


def _sort_value(value: Any) -> str:
    """The raw number a table cell is sorted and filtered by; empty when unknown."""
    try:
        return str(float(value)) if value is not None else ""
    except (TypeError, ValueError):
        return ""


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _column_options(columns: Iterable[tuple[str, str]], selected: str = "", none: bool = False) -> str:
    options = ['<option value="">None</option>'] if none else []
    options += [
        f'<option value="{key}"{" selected" if key == selected else ""}>{escape(label)}</option>' for key, label in columns
    ]
    return "".join(options)


def _stat(value: float | None, digits: int = 0) -> str:
    return "–" if value is None else f"{value:,.{digits}f}"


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


def summarize_listings(listings: Any, new_emails: int = 0) -> dict[str, Any]:
    if isinstance(listings, (str, Path)):
        path = Path(listings)
        if not path.exists():
            return {
                "new_emails": new_emails,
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
    records = [record for record in records if record.get("is_active", True)]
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
        "new_emails": new_emails,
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


def _chart_html(figure: go.Figure, chart_id: str, height: int = 320, **layout: Any) -> str:
    figure.update_layout(template="plotly_white", height=height, showlegend=False, **_PLOT_LAYOUT)
    figure.update_layout(**layout)
    return figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=chart_id,
        config={"displaylogo": False, "responsive": True},
        post_script=_OPEN_LISTING_ON_CLICK,
    )


def _bar_chart(items: dict[str, int], chart_id: str) -> str:
    figure = go.Figure(go.Bar(
        x=list(items), y=list(items.values()), text=list(items.values()), textposition="outside", cliponaxis=False,
        marker={"color": _ACCENT}, hoverinfo="skip",
    ))
    figure.update_xaxes(type="category", showgrid=False)
    figure.update_yaxes(visible=False)
    return _chart_html(figure, chart_id, height=220, bargap=0.45, margin={"l": 8, "r": 8, "t": 24, "b": 32})


def _listing_markers(points: list[dict[str, Any]], x_key: str, y_key: str, marker: dict[str, Any]) -> go.Scatter:
    return go.Scatter(
        x=[point[x_key] for point in points],
        y=[point[y_key] for point in points],
        ids=[point["key"] for point in points],
        customdata=[[point["url"], point["key"]] for point in points],
        text=[point["tooltip"] for point in points],
        hovertemplate="%{text}<extra></extra>",
        mode="markers",
        marker={"size": 10, "opacity": 0.8, "line": {"color": "white", "width": 0.8}, **marker},
    )


def _scatter_chart(
    points: list[dict[str, Any]], x_key: str, y_key: str, x_title: str, y_title: str, chart_id: str
) -> str:
    points = [point for point in points if point[x_key] is not None and point[y_key] is not None]
    if not points:
        return "<div class='empty'>Not enough data yet.</div>"
    figure = go.Figure(_listing_markers(points, x_key, y_key, {"color": _ACCENT}))
    figure.update_xaxes(title=x_title)
    figure.update_yaxes(title=y_title)
    return _chart_html(figure, chart_id)


def _map_area(outline: Iterable[tuple[float, float]], color: str) -> go.Scatter:
    longitudes, latitudes = zip(*outline)
    return go.Scatter(
        x=longitudes, y=latitudes, mode="lines", fill="toself", fillcolor=color,
        line={"color": "#d6d3cd", "width": 1}, hoverinfo="skip",
    )


def _map_chart(points: list[dict[str, Any]]) -> str:
    if not points:
        return "<div class='empty'>No listing can be placed yet.</div>"
    priced = [point for point in points if point["price"] is not None]
    unpriced = [point for point in points if point["price"] is None]
    price_colors = {
        "color": [point["price"] for point in priced],
        "colorscale": _COLORSCALE,
        "colorbar": {"title": {"text": "CHF"}, "thickness": 10, "outlinewidth": 0},
    }
    lake = (*_LAKE_SHORE, (_LAKE_SHORE[-1][0], 46.40), (_LAKE_SHORE[0][0], 46.40))
    figure = go.Figure([
        _map_area(_LAUSANNE_OUTLINE, "#efece6"),
        _map_area(lake, "#dceaf1"),
        _listing_markers(unpriced, "lng", "lat", {"color": "#a8a29e"}),
        _listing_markers(priced, "lng", "lat", price_colors),
    ])
    for town, (longitude, latitude) in _MAP_TOWNS.items():
        figure.add_annotation(x=longitude, y=latitude, text=town, showarrow=False, yshift=-14, font={"size": 11})
    figure.add_annotation(x=6.59, y=46.49, text="Lake Geneva", showarrow=False, font={"color": "#6b93a8"})
    figure.update_xaxes(range=[6.49, 6.73], visible=False)
    # A degree of latitude is longer than a degree of longitude here.
    figure.update_yaxes(
        range=[46.47, 46.61], visible=False, scaleanchor="x", scaleratio=1 / math.cos(math.radians(46.5))
    )
    return _chart_html(figure, "listing-map", height=360, margin={"l": 8, "r": 8, "t": 8, "b": 8})


def generate_dashboard(listings: Any, output_path: str | None = None, new_emails: int = 0) -> tuple[str, dict[str, Any]]:
    summary = summarize_listings(listings, new_emails=new_emails)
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
    custom_data = []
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
        rooms = _rooms_for(record)
        surface = _surface_for(record)
        price_per_m2 = round(price / surface, 2) if price is not None and surface else None
        npa = record.get("npa")
        key = str(record.get("property_key") or "")
        row_attributes = gone_button = star_button = ""
        if key:
            row_attributes = f' data-key="{escape(key)}" data-last-seen="{escape(str(record.get("last_seen") or ""))}"'
            gone_button = '<button type="button" class="gone-button">Gone</button>'
            star_button = '<button type="button" class="star-button" aria-label="Favourite" aria-pressed="false">☆</button>'
            if not record.get("is_active", True):
                row_attributes += " data-gone"
        place = " ".join(str(value) for value in (address, record.get("commune"), npa) if value).lower()
        row_attributes += (
            f' data-price="{_sort_value(price)}" data-rooms="{_sort_value(rooms)}"'
            f' data-surface="{_sort_value(surface)}" data-sqm="{_sort_value(price_per_m2)}"'
            f' data-place="{escape(place)}"'
        )
        title_cell = escape(title)
        if url:
            title_cell = (
                f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">'
                f"{title_cell}</a>"
            )
        rows.append(
            """
            <tr{row_attributes}>
              <td>{star_button}</td>
              <td>{title}</td>
              <td>{source}</td>
              <td>{address}</td>
              <td data-sort="{npa_sort}">{npa}</td>
              <td data-sort="{price_sort}">{price}</td>
              <td data-sort="{rooms_sort}">{rooms}</td>
              <td data-sort="{surface_sort}">{surface}</td>
              <td data-sort="{sqm_sort}">{price_per_m2}</td>
              <td class="days-since-seen" data-sort="{days_sort}">{days_since_seen}</td>
              <td><details><summary>Show</summary><div class="listing-details">{details}</div></details></td>
              <td>{gone_button}</td>
            </tr>
            """.format(
                row_attributes=row_attributes,
                gone_button=gone_button,
                star_button=star_button,
                title=title_cell,
                source=escape(source),
                address=escape(address),
                npa=escape(str(npa or "-")),
                price=escape(f"{price:,.0f}" if price is not None else "-"),
                rooms=escape(str(rooms) if rooms is not None else "-"),
                surface=escape(str(surface) if surface is not None else "-"),
                price_per_m2=f"{price_per_m2:,.0f}" if price_per_m2 is not None else "-",
                days_since_seen=days_since_seen if days_since_seen is not None else "-",
                npa_sort=_sort_value(npa),
                price_sort=_sort_value(price),
                rooms_sort=_sort_value(rooms),
                surface_sort=_sort_value(surface),
                sqm_sort=_sort_value(price_per_m2),
                days_sort=_sort_value(days_since_seen),
                details=details or "<span class='empty'>No additional details</span>",
            )
        )

        point = {
            "key": key,
            "title": title,
            "url": url,
            "price": price,
            "surface": surface,
            "rooms": rooms,
            "pricePerM2": price / surface if price is not None and surface else None,
            "tooltip": tooltip,
        }
        chart_data.append(point)
        custom_point = {
            **point,
            "daysSinceSeen": days_since_seen,
            "yearBuilt": _number(record.get("year_built")),
            "land": _number(record.get("land_m2")),
            "source": escape(source),
            **{
                field: escape(str(record[field]))
                for field, _ in _CUSTOM_CATEGORY_COLUMNS
                if field != "source" and record.get(field) not in (None, "")
            },
        }
        custom_data.append(custom_point)
        map_location = _map_location(record, index)
        if map_location is not None:
            latitude, longitude, _ = map_location
            located_point = {**point, "lat": latitude, "lng": longitude}
            located_point["distance"] = _distance_to_commune(located_point, _DEFAULT_COMMUNE)
            custom_point["distance"] = located_point["distance"]
            custom_point["distances"] = {
                commune: _distance_to_commune(located_point, commune) for commune in _COMMUNE_POSTCODES
            }
            map_data.append(located_point)

    price_chart = _bar_chart(summary["price_bands"], "price-bands-chart")
    room_chart = _bar_chart(summary["room_bands"], "room-bands-chart")
    surface_chart = _bar_chart(summary["surface_bands"], "surface-bands-chart")

    unlocated_count = len(records) - len(map_data)
    price_surface_chart = _scatter_chart(
        chart_data, "surface", "price", "Surface (m²)", "Price (CHF)", "price-surface-chart"
    )
    price_rooms_chart = _scatter_chart(
        chart_data, "rooms", "price", "Rooms", "Price (CHF)", "price-rooms-chart"
    )
    sqm_surface_chart = _scatter_chart(
        chart_data, "surface", "pricePerM2", "Surface (m²)", "Price per m² (CHF)", "sqm-surface-chart"
    )
    price_distance_chart = _scatter_chart(
        map_data, "distance", "price", "Distance (km)", "Price (CHF)", "price-distance-chart"
    )
    sqm_distance_chart = _scatter_chart(
        map_data, "distance", "pricePerM2", "Distance (km)", "Price per m² (CHF)", "sqm-distance-chart"
    )
    sortable_headers = "".join(
        f'<th><button type="button" class="sort-button">{escape(column)}</button></th>' for column in _SORTABLE_COLUMNS
    )
    commune_options = "".join(
        f'<option value="{commune}"{" selected" if commune == _DEFAULT_COMMUNE else ""}>'
        f'{commune.title().replace("-Sur-", "-sur-")}</option>'
        for commune in _COMMUNE_POSTCODES
    )

    stats = (
        ("Median price", _stat(summary["median_price_chf"]), "CHF"),
        ("Average price", _stat(summary["average_price_chf"]), "CHF"),
        ("Price per m²", _stat(summary["price_per_m2"]), "CHF"),
        ("Average rooms", _stat(summary["average_rooms"], 1), ""),
        ("Average surface", _stat(summary["average_surface_m2"]), "m²"),
        ("Sources", str(len(summary["by_source"])), ""),
    )
    stat_cards = "".join(
        f'<div class="stat"><span>{label}</span><strong>{value}{f" <small>{unit}</small>" if unit else ""}</strong></div>'
        for label, value, unit in stats
    )

    html = f"""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Housing monitor</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>{_STYLE}</style>
  <script>{get_plotlyjs()}</script>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Housing monitor</h1>
        <p class="muted">{summary['total_listings']} listings · {summary['new_emails']} new emails</p>
      </div>
      <div class="tabs" role="tablist" aria-label="Dashboard views">
        <button class="tab-button" id="overview-tab" role="tab" aria-controls="overview-panel" aria-selected="true">Overview</button>
        <button class="tab-button" id="listings-tab" role="tab" aria-controls="listings-panel" aria-selected="false">Listings<span class="count">{summary['total_listings']}</span></button>
      </div>
    </header>

    <label class="check"><input type="checkbox" id="hide-gone" autocomplete="off"> <span>Hide gone (<span id="gone-count">0</span>)</span></label>

    <section class="tab-panel" id="overview-panel" role="tabpanel" aria-labelledby="overview-tab">
      <div class="stats">{stat_cards}</div>

      <label class="toolbar" title="Straight line to the center of the commune's postal code">
        Distances from <select id="distance-commune" autocomplete="off">{commune_options}</select>
      </label>

      <div class="panel wide">
        <h2>Explore</h2>
        <div class="controls">
          <label class="field">X<select id="custom-x" autocomplete="off">{_column_options(_CUSTOM_NUMERIC_COLUMNS, "surface")}</select></label>
          <label class="field">Y<select id="custom-y" autocomplete="off">{_column_options(_CUSTOM_NUMERIC_COLUMNS, "price")}</select></label>
          <label class="field">Colour<select id="custom-color" autocomplete="off">{_column_options(_CUSTOM_CATEGORY_COLUMNS + _CUSTOM_NUMERIC_COLUMNS, "source", none=True)}</select></label>
          <label class="field">Shape<select id="custom-shape" autocomplete="off">{_column_options(_CUSTOM_CATEGORY_COLUMNS, none=True)}</select></label>
          <label class="field">X title<input type="text" id="custom-xlabel" value="Surface (m²)" autocomplete="off"></label>
          <label class="field">Y title<input type="text" id="custom-ylabel" value="Price (CHF)" autocomplete="off"></label>
        </div>
        <div id="custom-chart"></div>
      </div>

      <div class="grid">
        <div class="panel"><h2>Price vs surface</h2>{price_surface_chart}</div>
        <div class="panel"><h2>Price vs rooms</h2>{price_rooms_chart}</div>
        <div class="panel"><h2>Price per m² vs surface</h2>{sqm_surface_chart}</div>
        <div class="panel">
          <h2>Map</h2>
          <p class="muted">Approximate locations · {len(map_data)} placed · {unlocated_count} without location</p>
          {_map_chart(map_data)}
        </div>
        <div class="panel"><h2>Price vs distance</h2>{price_distance_chart}</div>
        <div class="panel"><h2>Price per m² vs distance</h2>{sqm_distance_chart}</div>
      </div>

      <div class="grid three">
        <div class="panel"><h2>Price bands</h2>{price_chart}</div>
        <div class="panel"><h2>Room bands</h2>{room_chart}</div>
        <div class="panel"><h2>Surface bands</h2>{surface_chart}</div>
      </div>
    </section>

    <section class="tab-panel" id="listings-panel" role="tabpanel" aria-labelledby="listings-tab" hidden>
      <div class="panel">
        <div class="controls filters">
          <label class="field">Max price<input type="number" id="filter-max-price" min="0" step="10000" autocomplete="off"></label>
          <label class="field">Min rooms<input type="number" id="filter-min-rooms" min="0" step="0.5" autocomplete="off"></label>
          <label class="field">Min surface<input type="number" id="filter-min-surface" min="0" step="5" autocomplete="off"></label>
          <label class="field">Max CHF/m²<input type="number" id="filter-max-sqm" min="0" step="500" autocomplete="off"></label>
          <label class="field">Place<input type="search" id="filter-place" autocomplete="off"></label>
          <label class="check"><input type="checkbox" id="filter-favourites" autocomplete="off"> Favourites only (<span id="favourite-count">0</span>)</label>
          <button type="button" id="reset-filters">Reset</button>
          <span class="muted push"><span id="shown-count">{len(rows)}</span> of {len(rows)}</span>
        </div>
        <div class="controls">
          <button type="button" id="export-gone">Export gone</button>
          <span class="muted push">With housing-dashboard, gone marks and favourites are saved at once. Opened as a file, favourites can't be changed and gone marks stay in this browser: put the export in the data folder.</span>
        </div>
        <div class="table-wrap"><table class="listing-table">
          <thead><tr><th aria-label="Favourite"></th>{sortable_headers}<th>Details</th><th></th></tr></thead>
          <tbody>{''.join(rows) if rows else '<tr><td colspan="12" class="empty">No listings yet.</td></tr>'}</tbody>
        </table></div>
      </div>
    </section>
  </div>
  <dialog id="gone-dialog" aria-labelledby="gone-dialog-title">
    <form method="dialog">
      <h2 id="gone-dialog-title">Is this listing still there?</h2>
      <p class="muted" id="gone-dialog-listing"></p>
      <div class="controls">
        <button value="">Still there</button>
        <button value="gone">Gone</button>
        <button value="favourite" id="dialog-favourite">Add to favourites</button>
      </div>
    </form>
  </dialog>
  <script>
    document.querySelectorAll('.tab-button').forEach(button => {{
      button.addEventListener('click', () => {{
        document.querySelectorAll('.tab-button').forEach(tab => tab.setAttribute('aria-selected', 'false'));
        document.querySelectorAll('.tab-panel').forEach(panel => panel.hidden = true);
        button.setAttribute('aria-selected', 'true');
        document.getElementById(button.getAttribute('aria-controls')).hidden = false;
      }});
    }});
    const chartDistances = {json.dumps(_chart_distances(map_data), ensure_ascii=False)};
    document.getElementById('distance-commune').addEventListener('change', event => {{
      for (const [chartId, distances] of Object.entries(chartDistances)) {{
        Plotly.update(chartId, {{x: [distances[event.target.value]]}}, {{'xaxis.autorange': true}}, [0]);
      }}
      applyMarks();
      customPoints.forEach(point => {{ if (point.distances) point.distance = point.distances[event.target.value]; }});
      renderCustomChart();
    }});
    const chartTheme = {json.dumps({'layout': _PLOT_LAYOUT, 'accent': _ACCENT, 'colorscale': _COLORSCALE, 'goneMarker': _GONE_MARKER, 'favouriteMarker': _FAVOURITE_MARKER})};
    const customPoints = {json.dumps(custom_data, ensure_ascii=False).replace("<", "\\u003c")};
    const customNumericColumns = {json.dumps([key for key, _ in _CUSTOM_NUMERIC_COLUMNS])};
    {_CUSTOM_CHART_SCRIPT}
    {_LISTING_TABLE_SCRIPT}
    {_GONE_LISTINGS_SCRIPT}
    {_FAVOURITES_SCRIPT}
  </script>
</body>
</html>
"""

    html_path.write_text(html, encoding="utf-8")
    return str(html_path), summary


__all__ = ["summarize_listings", "generate_dashboard"]
