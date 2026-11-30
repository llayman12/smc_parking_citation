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
    # WA protected classes measurable in the ACS (see analysis/protected_classes.md)
    "b05002": {"nativity_total": "B05002_E001", "foreign_born": "B05002_E013"},          # national origin
    "b05001": {"citizen_total": "B05001_E001", "noncitizen": "B05001_E006"},              # citizenship
    "c16002": {"lang_hh_total": "C16002_E001", "lep_spanish": "C16002_E004", "lep_ie": "C16002_E007",
               "lep_api": "C16002_E010", "lep_other": "C16002_E013"},                    # limited English households
    "b18101": {"dis_total": "B18101_E001", **{f"dis_{i:03d}": f"B18101_E{i:03d}"
               for i in (4, 7, 10, 13, 16, 19, 23, 26, 29, 32, 35, 38)}},               # disability, by sex x age
    "b21001": {"vet_total": "B21001_E001", "veterans": "B21001_E002"},                    # veteran status
    "b01001": {"sex_total": "B01001_E001", "male": "B01001_E002"},                        # sex
}
# margins of error kept for these (ACS 90% MOE), to judge which tract shares are too noisy to use
MOE_VARS = {"race_total", "nh_white", "nh_black", "nh_aian", "nh_asian", "nh_nhpi", "hispanic", "med_hh_income",
            "foreign_born", "nativity_total", "noncitizen", "citizen_total", "lang_hh_total", "lep_spanish",
            "lep_ie", "lep_api", "lep_other", "dis_total", "vet_total", "veterans", "sex_total", "male",
            *[f"dis_{i:03d}" for i in (4, 7, 10, 13, 16, 19, 23, 26, 29, 32, 35, 38)]}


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
        if name in MOE_VARS:
            out[name + "_moe"] = pd.to_numeric(df[var.replace("_E", "_M")], errors="coerce").clip(lower=0)
    return out.set_index("geoid")


PL_URL = ("https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/"
          "Washington/wa2020.pl.zip")


def decennial_race(cache):
    """2020 Census redistricting counts (P.L. 94-171, table P2: Hispanic or Latino, and not Hispanic by race)
    for King County tracts. Full counts, so no sampling error (unlike ACS tract race shares, whose CVs
    exceed 30% in most Seattle tracts for Black and Hispanic residents)."""
    z = zipfile.ZipFile(fetch(PL_URL, cache))
    geo = {}
    with z.open("wageo2020.pl") as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            c = line.split("|")
            if c[2] == "140" and c[9].startswith("53033"):
                geo[c[7]] = c[9]
    rows = []
    with z.open("wa000012020.pl") as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            c = line.split("|")
            if c[4] in geo:
                p2 = [int(v) for v in c[76:87]]   # P2_001N .. P2_011N
                rows.append({"geoid": geo[c[4]], "dec_total": p2[0], "dec_hispanic": p2[1], "dec_nh_white": p2[4],
                             "dec_nh_black": p2[5], "dec_nh_aian": p2[6], "dec_nh_asian": p2[7],
                             "dec_nh_nhpi": p2[8], "dec_nh_multi": p2[10]})
    d = pd.DataFrame(rows).set_index("geoid")
    for k in ["hispanic", "nh_white", "nh_black", "nh_aian", "nh_asian", "nh_nhpi", "nh_multi"]:
        d[f"dec_pct_{k.replace('nh_', '')}"] = d[f"dec_{k}"] / d.dec_total
    d["dec_pct_poc"] = 1 - d.dec_pct_white
    return d


def share(df, num, den):
    """Proportion and its coefficient of variation (Census formula for a derived proportion; num/den may be
    lists of columns to sum, whose MOEs combine in quadrature)."""
    num, den = ([num] if isinstance(num, str) else num), ([den] if isinstance(den, str) else den)
    x, y = df[num].sum(axis=1), df[den].sum(axis=1)
    mx = (df[[c + "_moe" for c in num]] ** 2).sum(axis=1) ** .5
    my = (df[[c + "_moe" for c in den]] ** 2).sum(axis=1) ** .5
    p = x / y
    inner = mx ** 2 - p ** 2 * my ** 2
    inner = inner.where(inner >= 0, mx ** 2 + p ** 2 * my ** 2)   # Census rule when the difference is negative
    moe = inner ** .5 / y
    return p, (moe / 1.645) / p.where(p > 0)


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

    df = tracts.drop(columns="geometry").set_index("geoid").join(acs).join(jobs).join(decennial_race(cache))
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
    dis = [f"dis_{i:03d}" for i in (4, 7, 10, 13, 16, 19, 23, 26, 29, 32, 35, 38)]
    lep = ["lep_spanish", "lep_ie", "lep_api", "lep_other"]
    for col, num, den in [("pct_white", "nh_white", "race_total"), ("pct_black", "nh_black", "race_total"),
                          ("pct_hispanic", "hispanic", "race_total"), ("pct_asian", "nh_asian", "race_total"),
                          ("pct_aian", "nh_aian", "race_total"), ("pct_nhpi", "nh_nhpi", "race_total"),
                          ("pct_foreign_born", "foreign_born", "nativity_total"),
                          ("pct_noncitizen", "noncitizen", "citizen_total"), ("pct_lep_hh", lep, "lang_hh_total"),
                          ("pct_disability", dis, "dis_total"), ("pct_veteran", "veterans", "vet_total"),
                          ("pct_male", "male", "sex_total")]:
        df[col], df[col + "_cv"] = share(df, num, den)
    df["pct_poc_cv"] = df.pct_white_cv * df.pct_white / (1 - df.pct_white)   # same MOE, complement proportion
    df["pop_density"] = df["pop"] / df.land_sqmi
    df["job_density"] = df.jobs / df.land_sqmi
    df.to_csv(os.path.join(a.out, "tracts.csv"))
    tracts.to_file(os.path.join(a.out, "tracts.gpkg"), driver="GPKG")
    s = df[df.in_seattle]
    print(f"{len(df)} King County tracts, {len(s)} in Seattle; Seattle pop {s['pop'].sum():,.0f}, "
          f"jobs {s.jobs.sum():,.0f} (LODES {jobs.lodes_year.iloc[0] if jobs is not None else 'n/a'})")


if __name__ == "__main__":
    main()
