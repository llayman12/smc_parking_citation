"""Block-face-level context for the time-limited parking analysis. Everything is public and keyless.

    python analysis/fetch_tl_context.py --out C:\\SMCData\\analysis

Downloads to <out>/tl/:
  blockface_full.gpkg  SDOT Blockface with time-limit, hours, RPZ and paid fields
  streets.parquet      Seattle Streets: COMPKEY -> arterial class, speed limit
  zoning.gpkg          generalized zoning polygons
  villages.gpkg        urban centres and villages
  bia.gpkg             Business Improvement Areas (OED)
  business.parquet     active business-license locations: NAICS code and point only (no names or contacts)
  blocks.parquet       2020 Census blocks in King County: internal point, population by race/ethnicity (P2),
                       and LODES jobs (total, retail, accommodation & food)
  bg_acs.parquet       ACS 2020-24 block-group median household income and renter share
"""
import argparse, io, json, os, sys, time, urllib.parse, urllib.request, zipfile
import pandas as pd
import geopandas as gpd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_tracts import fetch, PL_URL, LODES, ACS_URL, ACS_YEAR  # noqa: E402

AGOL = "https://services.arcgis.com/ZOyb2t4B0UYuYNYH/ArcGIS/rest/services/{}/FeatureServer/{}/query"


def get(url, params):
    q = url + "?" + urllib.parse.urlencode(params)
    for wait in (0, 5, 30, 90):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(q, timeout=300) as r:
                d = json.load(r)
            if "error" not in d:
                return d
            print("error", d["error"], file=sys.stderr)
        except Exception as e:
            print("retry:", e, file=sys.stderr)
    raise RuntimeError("query failed: " + url)


def layer(service, fields, layer_id=0, geometry=True):
    url, feats, offset = AGOL.format(service, layer_id), [], 0
    while True:
        d = get(url, {"where": "1=1", "outFields": ",".join(fields), "outSR": 4326,
                      "f": "geojson" if geometry else "json", "returnGeometry": str(geometry).lower(),
                      "orderByFields": "OBJECTID" if service != "Seattle_Business_License" else "objectid",
                      "resultOffset": offset, "resultRecordCount": 2000})
        batch = d["features"]
        feats += batch
        offset += len(batch)
        more = d.get("properties", {}).get("exceededTransferLimit") if geometry else d.get("exceededTransferLimit")
        if not batch or not (more or len(batch) == 2000):
            break
    print(f"  {service}: {len(feats):,}", file=sys.stderr)
    if geometry:
        return gpd.GeoDataFrame.from_features(feats, crs=4326)
    return pd.DataFrame([f["attributes"] for f in feats])


def blocks(cache):
    """2020 blocks (King County): internal point and P2 race/ethnicity counts, plus LODES jobs."""
    z = zipfile.ZipFile(fetch(PL_URL, cache))
    geo = {}
    with z.open("wageo2020.pl") as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            c = line.split("|")
            if c[2] == "750" and c[9].startswith("53033"):
                geo[c[7]] = (c[9], float(c[92]), float(c[93]))   # GEOCODE, INTPTLAT, INTPTLON
    rows = []
    with z.open("wa000012020.pl") as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            c = line.split("|")
            if c[4] in geo:
                g, lat, lon = geo[c[4]]
                p2 = [int(v) for v in c[76:87]]
                rows.append((g, lat, lon, p2[0], p2[1], p2[4], p2[5], p2[6], p2[7], p2[8], p2[10]))
    b = pd.DataFrame(rows, columns=["block", "lat", "lon", "pop", "hispanic", "nh_white", "nh_black", "nh_aian",
                                    "nh_asian", "nh_nhpi", "nh_multi"])
    for y in (2023, 2022, 2021):
        try:
            w = pd.read_csv(fetch(LODES.format(y=y), cache), dtype={"w_geocode": str},
                            usecols=["w_geocode", "C000", "CNS07", "CNS18"])
            break
        except Exception:
            continue
    w = w.rename(columns={"w_geocode": "block", "C000": "jobs", "CNS07": "jobs_retail", "CNS18": "jobs_food"})
    return b.merge(w, on="block", how="left").fillna({"jobs": 0, "jobs_retail": 0, "jobs_food": 0})


def bg_acs(cache):
    out = None
    for table, cols in [("b19013", {"bg_income": "B19013_E001"}),
                        ("b25003", {"bg_occ": "B25003_E001", "bg_renter": "B25003_E003"})]:
        path = fetch(ACS_URL.format(y=ACS_YEAR, t=table), cache)
        with open(path, encoding="utf-8") as f:
            header = f.readline().rstrip("\n").split("|")
            rows = [l.rstrip("\n").split("|") for l in f if l.startswith("1500000US53033")]
        d = pd.DataFrame(rows, columns=header)
        t = pd.DataFrame({"bg": d.GEO_ID.str[-12:]})
        for k, v in cols.items():
            t[k] = pd.to_numeric(d[v], errors="coerce")
        out = t if out is None else out.merge(t, on="bg", how="outer")
    out.loc[out.bg_income < 0, "bg_income"] = float("nan")
    out["bg_pct_renter"] = out.bg_renter / out.bg_occ
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    ap.add_argument("--only", choices=["bia"], help="fetch just this layer")
    a = ap.parse_args()
    d = os.path.join(a.out, "tl")
    cache = os.path.join(a.out, "cache")
    os.makedirs(d, exist_ok=True)
    if a.only == "bia":
        layer("OED_Business_Improvement_Areas", ["NAME", "ID"]).to_file(os.path.join(d, "bia.gpkg"), driver="GPKG")
        return

    bf_fields = ["OBJECTID", "ELMNTKEY", "SEGKEY", "SIDE", "UNITDESC", "BLOCKFACE_LENGTH", "PARKING_CATEGORY",
                 "PARKING_SPACES", "TOTAL_SPACES", "PAID_SPACES", "RPZ_SPACES", "TL_SPACES", "UNRESTRICTED",
                 "TOTAL_NOPARK", "TOTAL_ZONES", "PARKING_TIME_LIMIT", "START_TIME_WKD", "END_TIME_WKD",
                 "START_TIME_SAT", "END_TIME_SAT", "START_TIME_SUN", "END_TIME_SUN", "RPZ_ZONE", "RPZ_AREA",
                 "PAIDAREA", "SUBAREA", "PEAK_HOUR", "WKD_RATE1"]
    bf = layer_blockface(bf_fields)
    bf.to_file(os.path.join(d, "blockface_full.gpkg"), driver="GPKG")
    layer("Seattle_Streets_1", ["COMPKEY", "ARTCLASS", "ARTDESCRIPT", "SPEEDLIMIT", "ONEWAY", "SURFACEWIDTH"],
          geometry=False).to_parquet(os.path.join(d, "streets.parquet"))
    layer("Current_Land_Use_Zoning_Generalized_new", ["ZONING", "CLASS_DESC", "CATEGORY_DESC", "ZONELUT_DESC",
                                                       "PEDESTRIAN", "OVERLAY"]).to_file(os.path.join(d, "zoning.gpkg"), driver="GPKG")
    layer("Urban_Centers_and_Villages_Growth_Monitoring", ["UV_NAME", "UV_TYPE", "TYPE_NAME"]).to_file(
        os.path.join(d, "villages.gpkg"), driver="GPKG")
    layer("OED_Business_Improvement_Areas", ["NAME", "ID"]).to_file(os.path.join(d, "bia.gpkg"), driver="GPKG")
    biz = layer("Seattle_Business_License", ["BUSLIC_NAICS_CODE", "BUSLIC_LOCATION_TYPE"])
    biz["lon"], biz["lat"] = biz.geometry.x, biz.geometry.y
    pd.DataFrame(biz.drop(columns="geometry")).to_parquet(os.path.join(d, "business.parquet"))
    b = blocks(cache)
    b.to_parquet(os.path.join(d, "blocks.parquet"))
    bg_acs(cache).to_parquet(os.path.join(d, "bg_acs.parquet"))
    print(f"blockfaces {len(bf):,}; blocks {len(b):,} (pop {b['pop'].sum():,}, jobs {b.jobs.sum():,.0f})")


def layer_blockface(fields):
    url, feats, offset = ("https://services.arcgis.com/ZOyb2t4B0UYuYNYH/ArcGIS/rest/services/Blockface/"
                          "FeatureServer/1/query"), [], 0
    while True:
        d = get(url, {"where": "1=1", "outFields": ",".join(fields), "outSR": 4326, "f": "geojson",
                      "orderByFields": "OBJECTID", "resultOffset": offset, "resultRecordCount": 2000})
        feats += d["features"]
        offset += len(d["features"])
        if len(d["features"]) < 2000:
            break
    return gpd.GeoDataFrame.from_features(feats, crs=4326)


if __name__ == "__main__":
    main()
