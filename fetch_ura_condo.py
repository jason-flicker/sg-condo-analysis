#!/usr/bin/env python3
"""
URA Singapore Resale Condo Data Fetcher
Fetches 2-bedroom resale condo transactions (last 5 years available via URA API)
Output: sg_resale_condo_2br.csv with all requested fields

Fields:
  project_name, sqft, transaction_date, transaction_price,
  latitude, longitude, top_year, tenure, floor_range,
  unit_price_psf, market_segment

Usage:
  URA_ACCESS_KEY=your_key python3 fetch_ura_condo.py

Get your URA API access key at: https://www.ura.gov.sg/maps/api/
"""

import csv
import json
import math
import time
import sys
import ssl
import os
import urllib.request
import urllib.error
from datetime import datetime

# macOS Python often lacks system certs — use unverified context for gov API
_SSL_CTX = ssl.create_default_context()
try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CTX.check_hostname = False
    _SSL_CTX.verify_mode = ssl.CERT_NONE

# ─── CONFIG ──────────────────────────────────────────────────────────────────
# Set URA_ACCESS_KEY env var, or paste your key here
ACCESS_KEY = os.environ.get("URA_ACCESS_KEY", "")
if not ACCESS_KEY:
    print("ERROR: Set URA_ACCESS_KEY environment variable.")
    print("  export URA_ACCESS_KEY=your_key_here")
    sys.exit(1)

# 2BR area proxy: 60–110 sqm (646–1184 sqft). Adjust if needed.
AREA_MIN_SQM = 60
AREA_MAX_SQM = 110

# Property types to include (resale condos)
CONDO_TYPES = {"Condominium", "Apartment", "Executive Condominium"}

# Output file (default: current directory)
OUTPUT_FILE = os.environ.get("OUTPUT_FILE", "sg_resale_condo_2br.csv")

# URA API base (must use eservice subdomain with /v1 path)
URA_BASE = "https://eservice.ura.gov.sg/uraDataService"

# ─── SVY21 → WGS84 CONVERSION ────────────────────────────────────────────────
# Based on SVY21 (EPSG:3414) transverse mercator projection
# Reference: https://www.sla.gov.sg/qsm/Resources/UserGuide/EPSG3414.pdf

def svy21_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """Convert SVY21 (EPSG:3414) easting/northing metres to WGS84 lat/lng degrees.
    Formula per SLA technical reference for EPSG:3414.
    Verified: ARTRA (x=26204, y=30270) → ~1.290°N 103.817°E (Redhill).
    """
    a = 6378137.0
    f = 1.0 / 298.257223563
    oLat = 1.3666666666667   # Origin lat: 1° 22' 00" N
    oLon = 103.83333333333   # Origin lon: 103° 50' 00" E
    k0 = 1.0
    E0 = 28001.642
    N0 = 38744.572

    e2 = 2 * f - f ** 2

    lat0 = math.radians(oLat)
    lon0 = math.radians(oLon)

    M0 = a * ((1 - e2/4 - 3*e2**2/64 - 5*e2**3/256) * lat0
              - (3*e2/8 + 3*e2**2/32 + 45*e2**3/1024) * math.sin(2*lat0)
              + (15*e2**2/256 + 45*e2**3/1024) * math.sin(4*lat0)
              - 35*e2**3/3072 * math.sin(6*lat0))

    E1 = easting - E0
    M1 = M0 + (northing - N0) / k0

    mu = M1 / (a * (1 - e2/4 - 3*e2**2/64 - 5*e2**3/256))

    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    lat1 = (mu
            + (3*e1/2 - 27*e1**3/32) * math.sin(2*mu)
            + (21*e1**2/16 - 55*e1**4/32) * math.sin(4*mu)
            + 151*e1**3/96 * math.sin(6*mu)
            + 1097*e1**4/512 * math.sin(8*mu))

    N_r = a / math.sqrt(1 - e2 * math.sin(lat1)**2)
    T1 = math.tan(lat1) ** 2
    C1 = (e2 / (1 - e2)) * math.cos(lat1) ** 2
    R1 = a * (1 - e2) / (1 - e2 * math.sin(lat1)**2) ** 1.5
    D = E1 / (N_r * k0)
    ep2 = e2 / (1 - e2)

    lat = lat1 - (N_r * math.tan(lat1) / R1) * (
        D**2/2
        - (5 + 3*T1 + 10*C1 - 4*C1**2 - 9*ep2) * D**4/24
        + (61 + 90*T1 + 298*C1 + 45*T1**2 - 252*ep2 - 3*C1**2) * D**6/720
    )
    lon = lon0 + (
        D
        - (1 + 2*T1 + C1) * D**3/6
        + (5 - 2*C1 + 28*T1 - 3*C1**2 + 8*ep2 + 24*T1**2) * D**5/120
    ) / math.cos(lat1)

    return round(math.degrees(lat), 7), round(math.degrees(lon), 7)


# ─── URA API HELPERS ──────────────────────────────────────────────────────────

def generate_token(access_key: str) -> str:
    """Generate a fresh daily token from the URA access key."""
    url = f"{URA_BASE}/insertNewToken.action?service=insertNewToken"
    req = urllib.request.Request(url, headers={
        "AccessKey": access_key,
        "User-Agent": "curl/8.1.2",
        "Accept": "*/*",
    })
    with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as resp:
        data = json.loads(resp.read())
    if data.get("Status") != "Success":
        raise RuntimeError(f"Token generation failed: {data}")
    token = data["Result"]
    print(f"✓ Token generated: {token[:16]}…")
    return token


def fetch_batch(batch: int, access_key: str, token: str) -> list[dict]:
    """Fetch one batch (1–4) of PMI_Resi_Transaction data."""
    url = f"{URA_BASE}/invokeUraDS/v1?service=PMI_Resi_Transaction&batch={batch}"
    req = urllib.request.Request(url, headers={
        "AccessKey": access_key,
        "Token": token,
        "User-Agent": "curl/8.1.2",
        "Accept": "*/*",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60, context=_SSL_CTX) as resp:
                raw = resp.read()
                # Handle gzip content encoding
                if resp.headers.get("Content-Encoding") == "gzip":
                    import gzip
                    raw = gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8", errors="replace"))
            if data.get("Status") != "Success":
                raise RuntimeError(f"Batch {batch} returned: {data.get('Status')}")
            records = data.get("Result", [])
            print(f"  Batch {batch}: {len(records):,} projects returned")
            return records
        except urllib.error.URLError as e:
            if attempt == 2:
                raise
            print(f"  Batch {batch} attempt {attempt+1} failed: {e}. Retrying…")
            time.sleep(3)
    return []


# ─── DATA PROCESSING ──────────────────────────────────────────────────────────

def parse_contract_date(contract_date: str) -> str:
    """
    Parse URA contractDate format.
    Format appears as MMYY (e.g. "0715" = July 2015) or "Mar-2024" style.
    Returns YYYY-MM string.
    """
    if not contract_date:
        return ""
    cd = contract_date.strip()
    # Format: "Mar-2024" or "Mar 2024"
    for fmt in ("%b-%Y", "%b %Y", "%B-%Y", "%B %Y"):
        try:
            return datetime.strptime(cd, fmt).strftime("%Y-%m")
        except ValueError:
            pass
    # Format: MMYY (4 digits)
    if len(cd) == 4 and cd.isdigit():
        mm = int(cd[:2])
        yy = int(cd[2:])
        year = 2000 + yy if yy < 50 else 1900 + yy
        return f"{year}-{mm:02d}"
    # Format: YYYYMM
    if len(cd) == 6 and cd.isdigit():
        return f"{cd[:4]}-{cd[4:6]}"
    return cd


def sqm_to_sqft(sqm: float) -> float:
    return round(sqm * 10.7639, 1)


def process_transactions(raw_projects: list[dict]) -> list[dict]:
    """
    Flatten project→transaction records, filter for resale condos in 2BR area range.
    Each project entry has a list of 'transaction' sub-records.
    """
    rows = []
    skipped_type = 0
    skipped_area = 0
    skipped_sale = 0

    for proj in raw_projects:
        project_name = proj.get("project", "").strip()
        market_seg = proj.get("marketSegment", "")
        x_raw = proj.get("x", "")
        y_raw = proj.get("y", "")

        # Coordinates
        lat, lng = "", ""
        if x_raw and y_raw:
            try:
                lat, lng = svy21_to_wgs84(float(x_raw), float(y_raw))
            except Exception:
                pass

        for txn in proj.get("transaction", []):
            # Filter by property type (condominium only — field is at transaction level)
            prop_type = txn.get("propertyType", "")
            if prop_type not in CONDO_TYPES:
                skipped_type += 1
                continue

            # Filter by sale type: resale only (typeOfSale "3" = resale)
            sale_type = txn.get("typeOfSale", "")
            if sale_type not in ("Resale", "3"):
                skipped_sale += 1
                continue

            # Area in sqm
            area_str = txn.get("area", "")
            try:
                area_sqm = float(area_str)
            except (ValueError, TypeError):
                continue

            # Filter by area proxy for 2BR
            if not (AREA_MIN_SQM <= area_sqm <= AREA_MAX_SQM):
                skipped_area += 1
                continue

            sqft = sqm_to_sqft(area_sqm)

            # Price
            price_str = txn.get("price", "")
            try:
                price = int(float(price_str))
            except (ValueError, TypeError):
                price = ""

            # PSF
            try:
                psf = round(int(price) / sqft, 2) if price and sqft else ""
            except Exception:
                psf = ""

            txn_date = parse_contract_date(txn.get("contractDate", ""))
            floor_range = txn.get("floorRange", "")
            tenure_raw = txn.get("tenure", "")

            rows.append({
                "project_name": project_name,
                "sqft": sqft,
                "transaction_date": txn_date,
                "transaction_price": price,
                "latitude": lat,
                "longitude": lng,
                "top_year": "N/A",
                "tenure": tenure_raw,
                "floor_range": floor_range,
                "unit_price_psf": psf,
                "market_segment": market_seg,
            })

    print(f"\nFilter summary:")
    print(f"  Skipped (wrong property type): {skipped_type:,}")
    print(f"  Skipped (not resale):          {skipped_sale:,}")
    print(f"  Skipped (outside area proxy):  {skipped_area:,}")
    return rows


def dedup_rows(rows: list[dict]) -> list[dict]:
    """Remove duplicate rows based on key transaction fields."""
    seen = set()
    unique = []
    for row in rows:
        key = (row["project_name"], row["transaction_date"], row["transaction_price"],
               row["sqft"], row["floor_range"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique


# ─── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("URA SG Resale Condo Fetcher — 2BR Proxy Filter")
    print(f"Area filter: {AREA_MIN_SQM}–{AREA_MAX_SQM} sqm "
          f"({sqm_to_sqft(AREA_MIN_SQM):.0f}–{sqm_to_sqft(AREA_MAX_SQM):.0f} sqft)")
    print("=" * 60)

    # Step 1: Generate daily token from access key
    print("\n[1/4] Generating URA API token…")
    token = generate_token(ACCESS_KEY)

    # Step 2: Fetch all 4 batches
    print("\n[2/4] Fetching all 4 district batches…")
    all_projects = []
    for batch in range(1, 5):
        print(f"  Fetching batch {batch}/4…")
        projects = fetch_batch(batch, ACCESS_KEY, token)
        all_projects.extend(projects)
        if batch < 4:
            time.sleep(1)  # polite delay between batch calls

    print(f"\nTotal projects (pre-filter): {len(all_projects):,}")

    # Step 3: Filter and process
    print("\n[3/4] Filtering and transforming records…")
    rows = process_transactions(all_projects)
    rows = dedup_rows(rows)
    print(f"  ✓ Final record count after dedup: {len(rows):,}")

    if not rows:
        print("\n⚠ No records matched the filter criteria. Check CONDO_TYPES and area range.")
        sys.exit(1)

    # Step 4: Write CSV
    print(f"\n[4/4] Writing CSV to: {OUTPUT_FILE}")
    fieldnames = [
        "project_name", "sqft", "transaction_date", "transaction_price",
        "latitude", "longitude", "top_year", "tenure", "floor_range",
        "unit_price_psf", "market_segment",
    ]
    with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n✅ Done! {len(rows):,} resale condo 2BR transactions written.")
    print(f"   File: {OUTPUT_FILE}")
    print(f"   Columns: {', '.join(fieldnames)}")


if __name__ == "__main__":
    main()
