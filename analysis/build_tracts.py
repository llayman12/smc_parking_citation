"""Builds the tract-level covariate table for Seattle: ACS 5-year demographics, jobs (LEHD LODES), land area
and the Seattle city boundary. Everything comes from public Census files that need no API key.

    python analysis/build_tracts.py --out C:\\SMCData\\analysis

Writes tracts.gpkg (2020 tract polygons, King County, with an in_seattle flag) and tracts.csv (covariates).
Downloads are cached in <out>/cache.
"""
import argparse, gzip, io, os, sys, zipfile
import urllib.request
import pandas as pd
import geopandas as gpd

ACS_YEAR = 2024   # 2020-2024 5-year estimates, 2020 tract boundaries (same as the Census geocoder's)
ACS_URL = ("https://www2.census.gov/programs-surveys/acs/summary_file/{y}/table-based-SF/data/5YRData/"
           "acsdt5y{y}-{t}.dat")
TIGER = "https://www2.census.gov/geo/tiger/GENZ{y}/shp/cb_{y}_53_{layer}_500k.zip"
LODES = "https://lehd.ces.census.gov/data/lodes/LODES8/wa/wac/wa_wac_S000_JT00_{y}.csv.gz"
PREFIX = "1400000US53033"   # tracts in King County

# table -> {output column: ACS variable}
TABLES = {
    "b01003": {"pop": "B01003_E001"},
    "b03002": {"race_total": "B03002_E001", "nh_white": "B03002_E003", "nh_black": "B03002_E004",
               "nh_aian": "B03002_E005", "nh_asian": "B03002_E006", "nh_nhpi": "B03002_E007",
               "hispanic": "B03002_E012"},
    "b19013": {"med_hh_income": "B19013_E001"},
    "b17001": {"pov_universe": "B17001_E001", "pov_below": "B17001_E002"},
    "b25001": {"housing_units": "B25001_E001"},
    "b25003": {"occ_units": "B25003_E001", "renter_units": "B25003_E003"},
    "b25044": {"hh_total": "B25044_E001", "own_no_veh": "B25044_E003", "rent_no_veh": "B25044_E010"},
    "b25046": {"vehicles": "B25046_E001"},
    "b25024": {"units_struct_total": "B25024_E001", "units_1det": "B25024_E002", "units_1att": "B25024_E003"},
}


def fetch(url, cache):
    path = os.path.join(cache, url.rsplit("/", 1)[1])
    if not os.path.exists(path):
        print("downloading", url, file=sys.stderr)
        tmp = path + ".partial"
        with urllib.request.urlopen(url, timeout=600) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        os.replace(tmp, path)
    return path


def acs_table(table, cols, cache):
    path = fetch(ACS_URL.format(y=ACS_YEAR, t=table), cache)
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("|")
        rows = [l.rstrip("\n").split("|") for l in f if l.startswith(PREFIX)]
    df = pd.DataFrame(rows, columns=header)
    out = pd.DataFrame({"geoid": df["GEO_ID"].str[-11:]})
    for name, var in cols.items():
        out[name] = pd.to_numeric(df[var], errors="coerce")
    return out.set_index("geoid")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    cache = os.path.join(a.out, "cache")
    os.makedirs(cache, exist_ok=True)

    acs = pd.concat([acs_table(t, c, cache) for t, c in TABLES.items()], axis=1)
    acs.loc[acs.med_hh_income < 0, "med_hh_income"] = float("nan")   # suppressed / jam values

    tracts = gpd.read_file(fetch(TIGER.format(y=ACS_YEAR, layer="tract"), cache))
    tracts = tracts[tracts.COUNTYFP == "033"][["GEOID", "ALAND", "AWATER", "geometry"]].rename(columns={"GEOID": "geoid"})
    places = gpd.read_file(fetch(TIGER.format(y=ACS_YEAR, layer="place"), cache))
    seattle = places[places.NAME == "Seattle"].to_crs(2926).geometry.union_all()
    t2926 = tracts.to_crs(2926)   # WA State Plane North (ft)
    t2926["share_in_seattle"] = t2926.geometry.intersection(seattle).area / t2926.geometry.area
    tracts["share_in_seattle"] = t2926["share_in_seattle"].values
    tracts["in_seattle"] = tracts.share_in_seattle > 0.5

    # jobs located in each tract (workplace area characteristics), latest LODES year available
    jobs = None
    for y in (2023, 2022, 2021):
        try:
            p = fetch(LODES.format(y=y), cache)
        except Exception as e:
            print("LODES", y, "unavailable:", e, file=sys.stderr)
            continue
        w = pd.read_csv(p, dtype={"w_geocode": str}, usecols=["w_geocode", "C000"])
        jobs = w.assign(geoid=w.w_geocode.str[:11]).groupby("geoid").C000.sum().rename("jobs").to_frame()
        jobs["lodes_year"] = y
        break

    df = tracts.drop(columns="geometry").set_index("geoid").join(acs).join(jobs)
    df["land_sqmi"] = df.ALAND / 2589988.11
    df["pct_white"] = df.nh_white / df.race_total
    df["pct_black"] = df.nh_black / df.race_total
    df["pct_hispanic"] = df.hispanic / df.race_total
    df["pct_asian"] = df.nh_asian / df.race_total
    df["pct_poc"] = 1 - df.pct_white
    df["pct_poverty"] = df.pov_below / df.pov_universe
    df["pct_renter"] = df.renter_units / df.occ_units
    df["pct_no_vehicle"] = (df.own_no_veh + df.rent_no_veh) / df.hh_total
    df["pct_single_family"] = (df.units_1det + df.units_1att) / df.units_struct_total
    df["pop_density"] = df["pop"] / df.land_sqmi
    df["job_density"] = df.jobs / df.land_sqmi
    df.to_csv(os.path.join(a.out, "tracts.csv"))
    tracts.to_file(os.path.join(a.out, "tracts.gpkg"), driver="GPKG")
    s = df[df.in_seattle]
    print(f"{len(df)} King County tracts, {len(s)} in Seattle; Seattle pop {s['pop'].sum():,.0f}, "
          f"jobs {s.jobs.sum():,.0f} (LODES {jobs.lodes_year.iloc[0] if jobs is not None else 'n/a'})")


if __name__ == "__main__":
    main()
