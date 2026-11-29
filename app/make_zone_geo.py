"""Build zones.geojson for the app's route map. Run once, in the same folder as app.py.

    python make_zone_geo.py                      # downloads the NYC taxi zones from NYC Open Data
    python make_zone_geo.py --file my_zones.geojson   # or a GeoJSON / CSV you downloaded yourself
    (manual download: https://data.cityofnewyork.us/d/8meu-9t5y > Export > CSV or GeoJSON)

Output: zones.geojson (one shape per taxi zone, with zone_id, zone, borough, lat, lon).
Only the Python standard library is needed.
"""
import argparse
import json
import urllib.request
from pathlib import Path

import csv
import re
import sys

# NYC Open Data moved the taxi zones to dataset 8meu-9t5y; try each address until one works.
URLS = [
    "https://data.cityofnewyork.us/resource/8meu-9t5y.geojson?$limit=1000",
    "https://data.cityofnewyork.us/api/v3/views/8meu-9t5y/query.geojson?accessType=DOWNLOAD",
    "https://data.cityofnewyork.us/api/views/8meu-9t5y/rows.csv?accessType=DOWNLOAD",
]


def wkt_to_geom(wkt):
    """Turn MULTIPOLYGON / POLYGON text (lon lat pairs) into a GeoJSON geometry."""
    kind = "MultiPolygon" if wkt.strip().upper().startswith("MULTI") else "Polygon"
    polys = []
    for poly in re.findall(r"\(\(([^()]*(?:\)\s*,\s*\([^()]*)*)\)\)", wkt):
        rings = []
        for ring in re.split(r"\)\s*,\s*\(", poly):
            pts = [[float(a), float(b)] for a, b in (p.split()[:2] for p in ring.split(","))]
            rings.append(pts)
        polys.append(rings)
    if kind == "Polygon":
        return {"type": "Polygon", "coordinates": polys[0]}
    return {"type": "MultiPolygon", "coordinates": polys}


def csv_to_geojson(text):
    csv.field_size_limit(10**9)
    feats = []
    for row in csv.DictReader(text.splitlines()):
        low = {k.lower(): v for k, v in row.items()}
        wkt = low.get("the_geom") or low.get("geometry") or ""
        if not wkt.strip():
            continue
        props = {k: v for k, v in low.items() if k not in ("the_geom", "geometry")}
        feats.append({"type": "Feature", "properties": props, "geometry": wkt_to_geom(wkt)})
    return {"type": "FeatureCollection", "features": feats}


def fetch():
    last = None
    for url in URLS:
        try:
            print("Trying", url)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            raw = urllib.request.urlopen(req, timeout=180).read().decode("utf-8")
            return csv_to_geojson(raw) if url.endswith("DOWNLOAD") and "rows.csv" in url else json.loads(raw)
        except Exception as e:  # try the next address
            print("  failed:", e)
            last = e
    raise SystemExit(f"All downloads failed ({last}). Download the zones yourself and use --file (see the top of this file).")


def ring_area_centroid(ring):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        cr = x0 * y1 - x1 * y0
        a += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    a /= 2
    if abs(a) < 1e-15:
        xs = [p[0] for p in ring]; ys = [p[1] for p in ring]
        return 0.0, sum(xs) / len(xs), sum(ys) / len(ys)
    return abs(a), cx / (6 * a), cy / (6 * a)


def polygons(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def rnd(obj):
    if isinstance(obj, (int, float)):
        return round(obj, 5)
    return [rnd(o) for o in obj]


def pick(props, *names):
    low = {k.lower(): v for k, v in props.items()}
    for n in names:
        if n in low and low[n] not in (None, ""):
            return low[n]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="a GeoJSON you already downloaded")
    ap.add_argument("--out", default=str(Path(__file__).parent / "zones.geojson"))
    args = ap.parse_args()

    if args.file:
        raw = Path(args.file).read_text()
        gj = csv_to_geojson(raw) if args.file.lower().endswith(".csv") else json.loads(raw)
    else:
        gj = fetch()

    feats, skipped = [], 0
    for f in gj["features"]:
        p = f.get("properties", {})
        zid = pick(p, "location_id", "locationid", "zone_id")
        if zid is None or not f.get("geometry"):
            skipped += 1
            continue
        polys = polygons(f["geometry"])
        if not polys:
            skipped += 1
            continue
        best = max((ring_area_centroid(poly[0]) for poly in polys), key=lambda t: t[0])
        feats.append({
            "type": "Feature",
            "properties": {"zone_id": int(float(zid)), "zone": pick(p, "zone", "zone_name") or "",
                           "borough": pick(p, "borough") or "", "lon": round(best[1], 5), "lat": round(best[2], 5)},
            "geometry": {"type": f["geometry"]["type"], "coordinates": rnd(f["geometry"]["coordinates"])},
        })
    if not feats:
        raise SystemExit("No zones found. Check the file: it needs a location_id on every shape.")
    Path(args.out).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")))
    print(f"Wrote {args.out}: {len(feats)} zones ({skipped} skipped), {Path(args.out).stat().st_size / 1e6:.1f} MB")
    first = feats[0]["geometry"]["coordinates"]
    while isinstance(first[0], list):
        first = first[0]
    if abs(first[0]) > 180 or abs(first[1]) > 90:
        print("WARNING: coordinates do not look like longitude/latitude. Use the GeoJSON export, not the shapefile.")


if __name__ == "__main__":
    main()