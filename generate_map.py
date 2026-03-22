#!/usr/bin/env python3
"""
SG Resale Condo 2BR Interactive Map Generator
Reads sg_resale_condo_2br.csv + sg_rental_condo_600_1300sqft.csv → sg_condo_map.html

Metrics visualised:
  Fill color  = selected mode (PSF / CAGR / Price-to-Rent Ratio)
  Stroke color = CAGR of PSF over 5-year period    (red→grey→green)
  Radius       = transaction volume in last 1 year  (log scale)

Usage:
  python3 generate_map.py
  TXN_FILE=path/to/sg_resale_condo_2br.csv python3 generate_map.py

Input files (configurable via env vars):
  TXN_FILE    — transaction CSV from fetch_ura_condo.py (default: sg_resale_condo_2br.csv)
  RENTAL_FILE — rental CSV from fetch_ura_rental.py    (default: sg_rental_condo_600_1300sqft.csv)
  OUT_FILE    — output HTML path                        (default: sg_condo_map.html)
"""

import csv, json, math, os, statistics
from collections import defaultdict

TXN_FILE    = os.environ.get("TXN_FILE",    "sg_resale_condo_2br.csv")
RENTAL_FILE = os.environ.get("RENTAL_FILE", "sg_rental_condo_600_1300sqft.csv")
OUT_FILE    = os.environ.get("OUT_FILE",    "sg_condo_map.html")

# ── 1. Load transaction data ───────────────────────────────────────────────────

rows = []
with open(TXN_FILE, newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        rows.append(r)

all_dates = sorted(r["transaction_date"] for r in rows if r["transaction_date"])
max_date  = all_dates[-1]
yr, mo    = int(max_date[:4]), int(max_date[5:7])
ONE_YR_CUTOFF = f"{yr - 1}-{mo:02d}"
print(f"Transaction last-1-year window: {ONE_YR_CUTOFF} → {max_date}")

# ── 2. Load rental data → per-project median monthly rent ─────────────────────

rental_by_proj = defaultdict(list)
if os.path.exists(RENTAL_FILE):
    with open(RENTAL_FILE, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["monthly_rent"]:
                rental_by_proj[r["project_name"]].append(int(r["monthly_rent"]))
    print(f"Rental projects loaded: {len(rental_by_proj):,}")
else:
    print(f"Note: {RENTAL_FILE} not found — Price-to-Rent Ratio will be N/A for all projects")

# ── 3. Aggregate per project ──────────────────────────────────────────────────

by_project = defaultdict(list)
for r in rows:
    by_project[r["project_name"]].append(r)

projects = []
for name, txns in by_project.items():
    lat = lng = None
    for t in txns:
        if t["latitude"] and t["longitude"]:
            lat, lng = float(t["latitude"]), float(t["longitude"])
            break
    if lat is None:
        continue

    segs    = [t["market_segment"] for t in txns if t["market_segment"]]
    tenures = [t["tenure"] for t in txns if t["tenure"]]
    seg     = max(set(segs),    key=segs.count)    if segs    else ""
    tenure  = max(set(tenures), key=tenures.count) if tenures else ""

    sqfts    = [float(t["sqft"]) for t in txns if t["sqft"]]
    avg_sqft = round(statistics.mean(sqfts), 0) if sqfts else None

    dates = sorted(t["transaction_date"] for t in txns if t["transaction_date"])

    txns_1yr   = [t for t in txns if t["transaction_date"] >= ONE_YR_CUTOFF]
    psfs_1yr   = [float(t["unit_price_psf"]) for t in txns_1yr if t["unit_price_psf"]]
    prices_1yr = [int(t["transaction_price"]) for t in txns_1yr if t["transaction_price"]]
    avg_psf_1yr   = round(statistics.mean(psfs_1yr),   0) if psfs_1yr   else None
    avg_price_1yr = round(statistics.mean(prices_1yr), 0) if prices_1yr else None

    by_year = defaultdict(list)
    for t in txns:
        if t["unit_price_psf"]:
            by_year[t["transaction_date"][:4]].append(float(t["unit_price_psf"]))
    yearly = {y: statistics.median(v) for y, v in by_year.items() if v}
    cagr   = None
    if len(yearly) >= 2:
        ys    = sorted(yearly)
        n_yrs = int(ys[-1]) - int(ys[0])
        if n_yrs > 0 and yearly[ys[0]] > 0:
            cagr = round(((yearly[ys[-1]] / yearly[ys[0]]) ** (1 / n_yrs) - 1) * 100, 2)

    # Price-to-Rent Ratio: avg_sale_price / (median_monthly_rent × 12)
    ptr = None
    rents = rental_by_proj.get(name, [])
    if rents and avg_price_1yr:
        med_rent = statistics.median(rents)
        ptr      = round(avg_price_1yr / (med_rent * 12), 1)
        med_rent_display = round(med_rent, 0)
    else:
        med_rent_display = None

    projects.append({
        "project":    name,
        "lat":        lat,
        "lng":        lng,
        "segment":    seg,
        "tenure":     tenure,
        "avg_sqft":   avg_sqft,
        "n_total":    len(txns),
        "n_1yr":      len(txns_1yr),
        "psf_1yr":    avg_psf_1yr,
        "price_1yr":  avg_price_1yr,
        "cagr":       cagr,
        "ptr":        ptr,
        "med_rent":   med_rent_display,
        "date_from":  dates[0]  if dates else "",
        "date_to":    dates[-1] if dates else "",
    })

n_with_ptr = sum(1 for p in projects if p["ptr"] is not None)
print(f"Projects with geo:    {len(projects):,}")
print(f"With PSF (1yr):       {sum(1 for p in projects if p['psf_1yr'] is not None):,}")
print(f"With CAGR:            {sum(1 for p in projects if p['cagr'] is not None):,}")
print(f"With PTR:             {n_with_ptr:,}")

# ── 4. Percentile clipping for color scales ────────────────────────────────────

def percentile(data, pct):
    s = sorted(data)
    k = (len(s) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)

psf_vals  = [p["psf_1yr"] for p in projects if p["psf_1yr"] is not None]
cagr_vals = [p["cagr"]    for p in projects if p["cagr"]    is not None]
ptr_vals  = [p["ptr"]     for p in projects if p["ptr"]     is not None]

PSF_LO  = round(percentile(psf_vals,  5));  PSF_HI  = round(percentile(psf_vals,  95))
CAGR_LO = round(percentile(cagr_vals, 5), 1); CAGR_HI = round(percentile(cagr_vals, 95), 1)
PTR_LO  = round(percentile(ptr_vals,  5), 1) if ptr_vals else 0
PTR_HI  = round(percentile(ptr_vals,  95), 1) if ptr_vals else 100
PTR_MED = round(statistics.median(ptr_vals), 1) if ptr_vals else 0

print(f"PSF scale:  ${PSF_LO} – ${PSF_HI} /sqft")
print(f"CAGR scale: {CAGR_LO}% – {CAGR_HI}% p.a.")
if ptr_vals:
    print(f"PTR scale:  {PTR_LO}x – {PTR_HI}x  (median {PTR_MED}x)")

# ── 5. Generate HTML ──────────────────────────────────────────────────────────

data_json = json.dumps(projects, ensure_ascii=False)

med_psf  = round(statistics.median(psf_vals))
med_cagr = round(statistics.median(cagr_vals), 1)

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SG Resale Condo 2BR — Price Map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
         background: #1a1a2e; color: #e8e8f0; }}

  #map {{ position: absolute; inset: 0; }}

  /* ── Top bar ── */
  #topbar {{
    position: absolute; top: 0; left: 0; right: 0; z-index: 1000;
    background: rgba(20,20,40,0.92); backdrop-filter: blur(8px);
    padding: 10px 16px; display: flex; align-items: center; gap: 16px;
    border-bottom: 1px solid rgba(255,255,255,0.08);
  }}
  #topbar h1 {{ font-size: 15px; font-weight: 600; color: #fff; white-space: nowrap; letter-spacing: 0.3px; }}
  #topbar .subtitle {{ font-size: 11px; color: #8888aa; margin-left: 2px; }}
  .toggle-group {{ display: flex; gap: 4px; margin-left: auto; }}
  .toggle-btn {{
    padding: 6px 14px; border-radius: 20px; font-size: 12px; font-weight: 500;
    cursor: pointer; border: 1px solid rgba(255,255,255,0.18); transition: all .2s;
    background: rgba(255,255,255,0.06); color: #ccd;
  }}
  .toggle-btn.active {{
    background: #4a90e2; border-color: #4a90e2; color: #fff;
    box-shadow: 0 0 12px rgba(74,144,226,0.4);
  }}

  /* ── Legend ── */
  #legend {{
    position: absolute; bottom: 40px; left: 12px; z-index: 1000;
    background: rgba(20,20,40,0.9); backdrop-filter: blur(6px);
    border-radius: 10px; padding: 12px 14px; min-width: 210px;
    border: 1px solid rgba(255,255,255,0.08);
  }}
  #legend h3 {{ font-size: 11px; font-weight: 600; color: #aac; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.8px; }}
  .grad-bar {{ height: 10px; border-radius: 5px; margin-bottom: 4px; }}
  .grad-labels {{ display: flex; justify-content: space-between; font-size: 10px; color: #8898aa; }}
  .grad-labels span {{ font-weight: 500; }}
  #ptr-note {{ font-size: 10px; color: #8898aa; margin-top: 5px; line-height: 1.4; }}
  .legend-divider {{ border: none; border-top: 1px solid rgba(255,255,255,0.07); margin: 10px 0; }}
  .legend-row {{ display: flex; align-items: center; gap: 8px; margin: 4px 0; font-size: 11px; color: #aab; }}
  .legend-circle {{ width: 14px; height: 14px; border-radius: 50%; flex-shrink: 0; }}

  /* ── Stats panel ── */
  #stats {{
    position: absolute; bottom: 40px; right: 12px; z-index: 1000;
    background: rgba(20,20,40,0.9); backdrop-filter: blur(6px);
    border-radius: 10px; padding: 12px 14px;
    border: 1px solid rgba(255,255,255,0.08); min-width: 165px;
  }}
  #stats h3 {{ font-size: 11px; font-weight: 600; color: #aac; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.8px; }}
  .stat-row {{ display: flex; justify-content: space-between; font-size: 12px; padding: 3px 0; }}
  .stat-label {{ color: #8898aa; }}
  .stat-val {{ color: #e0e8ff; font-weight: 600; }}

  /* ── Popup ── */
  .leaflet-popup-content-wrapper {{
    background: rgba(22,22,42,0.97) !important;
    border-radius: 10px !important; border: 1px solid rgba(255,255,255,0.1) !important;
    box-shadow: 0 8px 32px rgba(0,0,0,0.5) !important; color: #e0e8ff !important;
  }}
  .leaflet-popup-tip {{ background: rgba(22,22,42,0.97) !important; }}
  .leaflet-popup-content {{ margin: 0 !important; }}
  .popup-inner {{ padding: 14px 16px; min-width: 240px; }}
  .popup-title {{ font-size: 14px; font-weight: 700; color: #fff; margin-bottom: 10px; line-height: 1.3; }}
  .popup-metrics {{ display: flex; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }}
  .popup-metric {{
    flex: 1; min-width: 70px; background: rgba(255,255,255,0.05); border-radius: 8px;
    padding: 8px 10px; text-align: center;
  }}
  .popup-metric .val {{ font-size: 15px; font-weight: 700; color: #7ec8e3; }}
  .popup-metric .lbl {{ font-size: 9px; color: #8898aa; text-transform: uppercase; letter-spacing: 0.5px; margin-top: 2px; }}
  .cagr-pos {{ color: #7bed9f; }}
  .cagr-neg {{ color: #ff6b6b; }}
  .ptr-lo   {{ color: #7bed9f; }}
  .ptr-hi   {{ color: #ff6b6b; }}
  .popup-divider {{ border: none; border-top: 1px solid rgba(255,255,255,0.07); margin: 8px 0; }}
  .popup-row {{ display: flex; justify-content: space-between; font-size: 11px; padding: 3px 0; }}
  .popup-key {{ color: #7788aa; }}
  .popup-val {{ color: #ccd5ee; font-weight: 500; text-align: right; max-width: 150px; }}
</style>
</head>
<body>

<div id="topbar">
  <div>
    <h1>🏢 SG Resale Condo 2BR — Price Map</h1>
    <div class="subtitle">URA data · {len(projects):,} projects · 2021–2026 · 2BR proxy (646–1,184 sqft)</div>
  </div>
  <div class="toggle-group">
    <button class="toggle-btn active" id="btn-psf"  onclick="setMode('psf')">🎨 Avg PSF (1yr)</button>
    <button class="toggle-btn"        id="btn-cagr" onclick="setMode('cagr')">📈 Annual Growth (5yr)</button>
    <button class="toggle-btn"        id="btn-ptr"  onclick="setMode('ptr')">💰 Price-to-Rent</button>
  </div>
</div>

<div id="map"></div>

<div id="legend">
  <h3 id="legend-title">Avg PSF · Last 12 Months</h3>
  <div class="grad-bar" id="grad-bar"></div>
  <div class="grad-labels">
    <span id="grad-lo"></span>
    <span id="grad-mid"></span>
    <span id="grad-hi"></span>
  </div>
  <div id="ptr-note" style="display:none">
    Lower = better rental yield<br>Higher = pricier relative to rent
  </div>
  <hr class="legend-divider">
  <div class="legend-row"><div class="legend-circle" style="background:#4a90e2;border:3px solid #1a9850"></div> Strong price growth (border)</div>
  <div class="legend-row"><div class="legend-circle" style="background:#4a90e2;border:3px solid #d73027"></div> Declining price (border)</div>
  <div class="legend-row"><div class="legend-circle" style="background:#9e9e9e;border:3px solid #888"></div> Insufficient data</div>
  <hr class="legend-divider">
  <div class="legend-row"><div class="legend-circle" style="background:#4a90e2;width:8px;height:8px;margin:0 5px"></div> Low 1yr volume</div>
  <div class="legend-row"><div class="legend-circle" style="background:#4a90e2;width:18px;height:18px;margin-left:-1px"></div> High 1yr volume</div>
</div>

<div id="stats">
  <h3>Overview</h3>
  <div class="stat-row"><span class="stat-label">Projects</span><span class="stat-val">{len(projects):,}</span></div>
  <div class="stat-row"><span class="stat-label">With 1yr PSF</span><span class="stat-val">{sum(1 for p in projects if p['psf_1yr'] is not None):,}</span></div>
  <div class="stat-row"><span class="stat-label">With CAGR</span><span class="stat-val">{sum(1 for p in projects if p['cagr'] is not None):,}</span></div>
  <div class="stat-row"><span class="stat-label">With PTR</span><span class="stat-val">{n_with_ptr:,}</span></div>
  <div class="stat-row"><span class="stat-label">Median PSF 1yr</span><span class="stat-val">${med_psf:,}/sqft</span></div>
  <div class="stat-row"><span class="stat-label">Median CAGR</span><span class="stat-val">{med_cagr:+.1f}% p.a.</span></div>
  <div class="stat-row"><span class="stat-label">Median PTR</span><span class="stat-val">{PTR_MED}x annual rent</span></div>
</div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
// ── Data ──────────────────────────────────────────────────────────────────────
const DATA    = {data_json};
const PSF_LO  = {PSF_LO},  PSF_HI  = {PSF_HI};
const CAGR_LO = {CAGR_LO}, CAGR_HI = {CAGR_HI};
const PTR_LO  = {PTR_LO},  PTR_HI  = {PTR_HI};

// ── Map init ──────────────────────────────────────────────────────────────────
const map = L.map('map', {{ center: [1.352, 103.820], zoom: 12, zoomControl: false }});
L.control.zoom({{ position: 'bottomright' }}).addTo(map);
L.tileLayer('https://{{s}}.basemaps.cartocdn.com/light_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
  attribution: '© OpenStreetMap contributors © CartoDB',
  subdomains: 'abcd', maxZoom: 19,
}}).addTo(map);

// ── Color utilities ───────────────────────────────────────────────────────────
const lerp = (a, b, t) => a + (b - a) * Math.max(0, Math.min(1, t));

function hexToRgb(h) {{
  return [parseInt(h.slice(1,3),16), parseInt(h.slice(3,5),16), parseInt(h.slice(5,7),16)];
}}

function interpColors(t, stops) {{
  t = Math.max(0, Math.min(1, t));
  const n = stops.length - 1;
  const i = Math.min(Math.floor(t * n), n - 1);
  const t2 = t * n - i;
  const [r1,g1,b1] = hexToRgb(stops[i]);
  const [r2,g2,b2] = hexToRgb(stops[i+1]);
  return `rgb(${{Math.round(lerp(r1,r2,t2))}},${{Math.round(lerp(g1,g2,t2))}},${{Math.round(lerp(b1,b2,t2))}})`;
}}

// Blue→Yellow→Red  (cheap PSF → expensive PSF)
const PSF_COLORS  = ['#4575b4','#74add1','#abd9e9','#e0f3f8','#ffffbf','#fee090','#fdae61','#f46d43','#d73027'];
// Red→Yellow→Green (slow CAGR → fast growth)
const CAGR_COLORS = ['#d73027','#f46d43','#fdae61','#fee08b','#ffffbf','#d9ef8b','#a6d96a','#66bd63','#1a9850'];
// Green→Yellow→Red (low PTR=good yield → high PTR=low yield)
const PTR_COLORS  = ['#1a9850','#66bd63','#a6d96a','#d9ef8b','#ffffbf','#fee08b','#fdae61','#f46d43','#d73027'];

function psfColor(v)  {{ return v == null ? '#9e9e9e' : interpColors((v-PSF_LO)/(PSF_HI-PSF_LO),   PSF_COLORS);  }}
function cagrColor(v) {{ return v == null ? '#9e9e9e' : interpColors((v-CAGR_LO)/(CAGR_HI-CAGR_LO),CAGR_COLORS); }}
function ptrColor(v)  {{ return v == null ? '#9e9e9e' : interpColors((v-PTR_LO)/(PTR_HI-PTR_LO),   PTR_COLORS);  }}

function cagrStroke(v) {{
  if (v == null) return '#888';
  return v > 3 ? '#1a9850' : v > 0 ? '#66bd63' : v > -3 ? '#fdae61' : '#d73027';
}}

function fillColor(p, mode) {{
  if (mode === 'cagr') return cagrColor(p.cagr);
  if (mode === 'ptr')  return ptrColor(p.ptr);
  return psfColor(p.psf_1yr);
}}

function radius(n) {{ return Math.max(5, Math.min(18, 5 + Math.sqrt(Math.max(n,0)) * 1.8)); }}

// ── Formatters ────────────────────────────────────────────────────────────────
const fmtPSF   = v => v != null ? '$' + v.toLocaleString() + '/sqft' : 'N/A';
const fmtCAGR  = v => v != null ? (v>=0?'+':'') + v.toFixed(1) + '% p.a.' : 'N/A';
const fmtPTR   = v => v != null ? v.toFixed(1) + 'x' : 'N/A';
const fmtRent  = v => v != null ? 'S$' + v.toLocaleString() + '/mo' : 'N/A';
const fmtPrice = v => v != null ? 'S$' + (v/1e6).toFixed(3) + 'M' : 'N/A';

// ── Popup ─────────────────────────────────────────────────────────────────────
function buildPopup(p) {{
  const segBadge = p.segment
    ? `<span style="background:rgba(74,144,226,0.2);padding:1px 6px;border-radius:10px;font-size:10px">${{p.segment}}</span>`
    : '';
  const cagrCls = p.cagr == null ? '' : p.cagr >= 0 ? 'cagr-pos' : 'cagr-neg';
  const ptrCls  = p.ptr  == null ? '' : p.ptr  <= {PTR_MED} ? 'ptr-lo' : 'ptr-hi';

  return `<div class="popup-inner">
    <div class="popup-title">${{p.project}} ${{segBadge}}</div>
    <div class="popup-metrics">
      <div class="popup-metric">
        <div class="val">${{p.psf_1yr != null ? p.psf_1yr.toLocaleString() : 'N/A'}}</div>
        <div class="lbl">PSF · 1yr</div>
      </div>
      <div class="popup-metric">
        <div class="val ${{cagrCls}}">${{fmtCAGR(p.cagr)}}</div>
        <div class="lbl">CAGR · 5yr</div>
      </div>
      <div class="popup-metric">
        <div class="val ${{ptrCls}}">${{fmtPTR(p.ptr)}}</div>
        <div class="lbl">Price-to-Rent</div>
      </div>
    </div>
    <hr class="popup-divider">
    <div class="popup-row"><span class="popup-key">Avg sale price (1yr)</span><span class="popup-val">${{fmtPrice(p.price_1yr)}}</span></div>
    <div class="popup-row"><span class="popup-key">Median monthly rent</span><span class="popup-val">${{fmtRent(p.med_rent)}}</span></div>
    <div class="popup-row"><span class="popup-key">Avg unit size</span><span class="popup-val">${{p.avg_sqft != null ? p.avg_sqft + ' sqft' : 'N/A'}}</span></div>
    <div class="popup-row"><span class="popup-key">Tenure</span><span class="popup-val">${{p.tenure || 'N/A'}}</span></div>
    <div class="popup-row"><span class="popup-key">Txns total / 1yr</span><span class="popup-val">${{p.n_total}} / ${{p.n_1yr}}</span></div>
    <div class="popup-row"><span class="popup-key">Period</span><span class="popup-val">${{p.date_from}} → ${{p.date_to}}</span></div>
  </div>`;
}}

// ── Draw circles ──────────────────────────────────────────────────────────────
let mode = 'psf';
let renderErrors = 0;

DATA.forEach(p => {{
  try {{
    if (p.lat == null || p.lng == null || isNaN(p.lat) || isNaN(p.lng)) return;
    const r      = radius(p.n_1yr);
    const circle = L.circleMarker([p.lat, p.lng], {{
      radius:      r,
      fillColor:   psfColor(p.psf_1yr),
      fillOpacity: 0.82,
      color:       cagrStroke(p.cagr),
      weight:      2.5,
    }});
    circle._proj = p;  // attach project data directly to the marker

    circle.bindTooltip(
      `<b>${{p.project}}</b><br>PSF: ${{fmtPSF(p.psf_1yr)}} · CAGR: ${{fmtCAGR(p.cagr)}} · PTR: ${{fmtPTR(p.ptr)}}<br>${{p.segment || ''}}`,
      {{ direction:'top', offset:[0,-r], sticky:false }}
    );
    circle.bindPopup(buildPopup(p), {{ maxWidth: 310 }});
    circle.addTo(map);
  }} catch(e) {{
    renderErrors++;
    console.warn('Skip project:', p && p.project, e);
  }}
}});
if (renderErrors) console.warn('Total render errors:', renderErrors);

// ── Mode toggle ───────────────────────────────────────────────────────────────
function setMode(m) {{
  mode = m;
  ['psf','cagr','ptr'].forEach(id =>
    document.getElementById('btn-' + id).classList.toggle('active', id === m)
  );
  map.eachLayer(layer => {{
    if (!layer._proj) return;
    layer.setStyle({{ fillColor: fillColor(layer._proj, m) }});
  }});
  updateLegend(m);
}}

// ── Legend ────────────────────────────────────────────────────────────────────
const gradCss = stops => 'linear-gradient(to right,' + stops.join(',') + ')';

function updateLegend(m) {{
  const title   = document.getElementById('legend-title');
  const bar     = document.getElementById('grad-bar');
  const lo      = document.getElementById('grad-lo');
  const mid     = document.getElementById('grad-mid');
  const hi      = document.getElementById('grad-hi');
  const ptrNote = document.getElementById('ptr-note');

  ptrNote.style.display = m === 'ptr' ? 'block' : 'none';

  if (m === 'psf') {{
    title.textContent    = 'Avg PSF · Last 12 Months';
    bar.style.background = gradCss(PSF_COLORS);
    lo.textContent  = '$' + PSF_LO.toLocaleString();
    mid.textContent = '$' + Math.round((PSF_LO + PSF_HI) / 2).toLocaleString();
    hi.textContent  = '$' + PSF_HI.toLocaleString() + '+';
  }} else if (m === 'cagr') {{
    title.textContent    = 'Annual Price Growth (CAGR 5yr)';
    bar.style.background = gradCss(CAGR_COLORS);
    lo.textContent  = CAGR_LO.toFixed(1) + '%';
    mid.textContent = '0%';
    hi.textContent  = '+' + CAGR_HI.toFixed(1) + '%';
  }} else {{
    title.textContent    = 'Price-to-Rent Ratio';
    bar.style.background = gradCss(PTR_COLORS);
    lo.textContent  = PTR_LO.toFixed(1) + 'x ✓';
    mid.textContent = '{PTR_MED}x';
    hi.textContent  = PTR_HI.toFixed(1) + 'x+';
  }}
}}

updateLegend('psf');
</script>
</body>
</html>
"""

with open(OUT_FILE, "w", encoding="utf-8") as f:
    f.write(html)

print(f"\n✅ Map written: {OUT_FILE}  ({len(html)//1024} KB)")
