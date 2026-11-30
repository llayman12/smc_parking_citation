"""Downloads SDOT's Blockface inventory (curb parking by block side: paid, RPZ, time-limited, unrestricted
spaces) and sums it by 2020 census tract. This is the exposure measure: where there is curb parking, and
of what kind.

    python analysis/fetch_curb.py --out C:\\SMCData\\analysis

Writes blockface.gpkg (one line per block side) and curb_by_tract.csv.
"""
import argparse, json, os, sys, time, urllib.parse, urllib.request
import geopandas as gpd
import pandas as pd

URL = "https://services.arcgis.com/ZOyb2t4B0UYuYNYH/ArcGIS/rest/services/Blockface/FeatureServer/1/query"
FIELDS = ["OBJECTID", "PARKING_CATEGORY", "BLOCKFACE_LENGTH", "TOTAL_SPACES", "PAID_SPACES", "RPZ_SPACES",
          "TL_SPACES", "UNRESTRICTED", "PARKING_SPACES", "TOTAL_NOPARK", "TOTAL_ZONES", "PEAK_HOUR", "RPZ_ZONE",
          "PAIDAREA", "SUBAREA", "PARKING_TIME_LIMIT"]
NUM = ["BLOCKFACE_LENGTH", "TOTAL_SPACES", "PAID_SPACES", "RPZ_SPACES", "TL_SPACES", "UNRESTRICTED",
       "PARKING_SPACES", "TOTAL_NOPARK", "TOTAL_ZONES"]


def get(params):
    q = URL + "?" + urllib.parse.urlencode(params)
    for wait in (0, 5, 30, 90):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(q, timeout=120) as r:
                d = json.load(r)
            if "error" not in d:
                return d
            print("error", d["error"], file=sys.stderr)
        except Exception as e:
            print("retry:", e, file=sys.stderr)
    raise RuntimeError("Blockface query failed")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    feats, offset = [], 0
    while True:
        d = get({"where": "1=1", "outFields": ",".join(FIELDS), "outSR": 4326, "f": "geojson",
                 "orderByFields": "OBJECTID", "resultOffset": offset, "resultRecordCount": 2000})
        feats += d["features"]
        offset += len(d["features"])
        if not d["features"] or not d.get("properties", {}).get("exceededTransferLimit", len(d["features"]) == 2000):
            break
    bf = gpd.GeoDataFrame.from_features(feats, crs=4326)
    for c in NUM:
        bf[c] = pd.to_numeric(bf[c], errors="coerce").fillna(0)
    bf = bf[bf.geometry.notna() & ~bf.geometry.is_empty]
    bf.to_file(os.path.join(a.out, "blockface.gpkg"), driver="GPKG")

    tracts = gpd.read_file(os.path.join(a.out, "tracts.gpkg"))[["geoid", "geometry"]].to_crs(2926)
    pts = bf.to_crs(2926)
    pts["geometry"] = pts.geometry.interpolate(0.5, normalized=True)   # block side midpoint
    j = gpd.sjoin(pts, tracts, predicate="within", how="inner")
    cat = j.pivot_table(index="geoid", columns="PARKING_CATEGORY", values="PARKING_SPACES", aggfunc="sum", fill_value=0)
    cat.columns = ["sp_" + c.lower().replace(" ", "_") for c in cat.columns]
    agg = j.groupby("geoid").agg(curb_ft=("BLOCKFACE_LENGTH", "sum"), blockfaces=("OBJECTID", "count"),
                                 spaces=("PARKING_SPACES", "sum"), paid_spaces=("PAID_SPACES", "sum"),
                                 rpz_spaces=("RPZ_SPACES", "sum"), tl_spaces=("TL_SPACES", "sum"),
                                 unrestricted_spaces=("UNRESTRICTED", "sum"), load_zones=("TOTAL_ZONES", "sum"))
    out = agg.join(cat)
    out.to_csv(os.path.join(a.out, "curb_by_tract.csv"))
    print(f"{len(bf)} block sides, {len(j)} placed in {len(out)} tracts; spaces {out.spaces.sum():,.0f}, "
          f"paid {out.paid_spaces.sum():,.0f}, RPZ {out.rpz_spaces.sum():,.0f}")


if __name__ == "__main__":
    main()
