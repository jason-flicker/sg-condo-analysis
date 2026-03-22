# SG Resale Condo 2BR — Price Analysis

Interactive map and data pipeline for Singapore resale condominium price analysis, filtered to 2-bedroom units (proxy: 646–1,184 sqft).

Data source: [URA Data Service API](https://www.ura.gov.sg/maps/api/) (PMI_Resi_Transaction)

## Scripts

### `fetch_ura_condo.py` — Download transaction data
Fetches 5 years of resale condo transactions from URA API across all 4 district batches. Converts SVY21 coordinates to WGS84 and outputs a CSV.

```bash
export URA_ACCESS_KEY=your_key_here
python3 fetch_ura_condo.py
# Output: sg_resale_condo_2br.csv (~34,000 records)
```

Optional env vars:
- `OUTPUT_FILE` — output path (default: `sg_resale_condo_2br.csv`)

Get a URA API key at: https://www.ura.gov.sg/maps/api/

### `generate_map.py` — Generate interactive HTML map
Reads the transaction CSV (and optionally a rental CSV) to produce a self-contained interactive Leaflet map.

```bash
python3 generate_map.py
# Output: sg_condo_map.html
```

Optional env vars:
- `TXN_FILE`    — transaction CSV path (default: `sg_resale_condo_2br.csv`)
- `RENTAL_FILE` — rental CSV path for Price-to-Rent ratio (default: `sg_rental_condo_600_1300sqft.csv`)
- `OUT_FILE`    — output HTML path (default: `sg_condo_map.html`)

## Map features

- **PSF mode** — fill color = average price per sqft (last 12 months)
- **CAGR mode** — fill color = 5-year compound annual growth rate
- **Price-to-Rent mode** — fill color = sale price ÷ (annual rent) ratio
- **Border color** — CAGR direction (green = growth, red = decline)
- **Circle size** — transaction volume in last 12 months
- Hover tooltip + click popup with full project details

## Data notes

- Bedroom count is not in URA transaction API — 2BR is proxied by unit area (60–110 sqm)
- TOP year is not available via public URA API (requires REALIS subscription)
- Coordinates from URA are in SVY21 (EPSG:3414), converted to WGS84
- Date range: last 5 years (URA API maximum)
- Market segments: CCR (Core Central Region), RCR (Rest of Central Region), OCR (Outside Central Region)
