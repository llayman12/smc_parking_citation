"""Downloads Seattle Customer Service Requests (Find It, Fix It / web / phone) about parked vehicles
(abandoned vehicle / 72-hour ordinance, and general parking enforcement) and places them in 2020 tracts.
These are the resident complaints; comparing them with tickets separates how often residents complain
from how often enforcement follows.

    python analysis/fetch_csr.py --out C:\\SMCData\\analysis

Writes csr_parking.parquet (one row per request, with geoid) and csr_by_tract.csv (counts per tract, 2021-2025).
"""
import argparse, json, os, sys, time, urllib.parse, urllib.request
import pandas as pd
import geopandas as gpd

URL = "https://data.seattle.gov/resource/5ngg-rpne.json"
TYPES = {"Abandoned Vehicle/72hr Parking Ordinance": "72hr", "Abandoned Vehicle": "72hr",
         "Parking Enforcement": "parking",
         "Unauthorized Encampment": "encampment"}   # tract-level signal of homelessness (and of complaints about it)
COLS = ["servicerequestnumber", "webintakeservicerequests", "createddate", "methodreceivedname",
        "servicerequeststatusname", "latitude", "longitude", "community_reporting_area", "zipcode"]


def get(params):
    q = URL + "?" + urllib.parse.urlencode(params)
    for wait in (0, 5, 30, 90):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(q, timeout=300) as r:
                return json.load(r)
        except Exception as e:
            print("retry:", e, file=sys.stderr)
    raise RuntimeError("CSR query failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    ap.add_argument("--since", default="2020-01-01")
    a = ap.parse_args()
    types = ",".join("'" + t.replace("'", "''") + "'" for t in TYPES)
    where = f"webintakeservicerequests in ({types}) AND createddate >= '{a.since}T00:00:00'"
    rows, offset = [], 0
    while True:
        batch = get({"$select": ",".join(COLS), "$where": where, "$order": "servicerequestnumber",
                     "$limit": 50000, "$offset": offset})
        rows += batch
        offset += len(batch)
        print(f"  {offset:,} requests", file=sys.stderr)
        if len(batch) < 50000:
            break
    df = pd.DataFrame(rows, columns=COLS)
    df["kind"] = df.webintakeservicerequests.map(TYPES)
    df["created"] = pd.to_datetime(df.createddate, errors="coerce")
    df["year"] = df.created.dt.year
    for c in ("latitude", "longitude"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    ok = df.latitude.between(47.4, 47.8) & df.longitude.between(-122.5, -122.2)
    pts = gpd.GeoDataFrame(df[ok], geometry=gpd.points_from_xy(df[ok].longitude, df[ok].latitude), crs=4326)
    tracts = gpd.read_file(os.path.join(a.out, "tracts.gpkg"))[["geoid", "geometry"]].to_crs(4326)
    j = gpd.sjoin(pts, tracts, predicate="within", how="left").drop(columns=["geometry", "index_right"])
    df = df.join(j[["geoid"]])
    df.drop(columns=["createddate"]).to_parquet(os.path.join(a.out, "csr_parking.parquet"))
    w = df[df.year.between(2021, 2025)]
    out = w.pivot_table(index="geoid", columns="kind", values="servicerequestnumber", aggfunc="count", fill_value=0)
    out.columns = [f"csr_{c}" for c in out.columns]
    out.to_csv(os.path.join(a.out, "csr_by_tract.csv"))
    print(f"{len(df):,} requests since {a.since}; located {df.geoid.notna().mean():.1%}")
    print(pd.crosstab(df.year, df.kind).to_string())


if __name__ == "__main__":
    main()
