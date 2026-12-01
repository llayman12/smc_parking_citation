"""One row per Seattle block face with its parking regulation, local demographics and the confounders that
plausibly decide where time limits go and how hard they're enforced; plus time-limit tickets matched to block
faces.

    python analysis/tl_build.py --out C:\\SMCData\\analysis

Needs <out>/tl/* (fetch_tl_context.py), tracts.gpkg/tracts.csv, tract_panel_rv.csv (for Community Reporting
Area), tickets_mech.parquet (taxonomy.py) and the citations CSV (lat/lon).
Writes tl/blockfaces.parquet and tl/tl_tickets.parquet.

Local measures use the block face's midpoint (WA State Plane North, feet):
  within 1/4 mile (1,320 ft): 2020 Census population by race/ethnicity (block internal points), LODES jobs
      (total, retail, accommodation & food), population-weighted block-group income and renter share
  within 1/8 mile (660 ft): business licences in retail (NAICS 44-45) and food & drink (722)
  at the midpoint: zoning category (nearest zone within 150 ft), urban centre/village, Business Improvement
      Area (excluding the hotel-only Tourism BIA) and distance to one, arterial class (street
      segment), distance to the nearest paid block face, paid spaces within 1/4 mile
"""
import argparse, os
import numpy as np
import pandas as pd
import geopandas as gpd
from scipy.spatial import cKDTree

FT = 2926
R_DEMO, R_BIZ = 1320, 660


def pts(df, lon="lon", lat="lat"):
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df[lon], df[lat]), crs=4326).to_crs(FT)


def radius_sum(src_xy, values, dst_xy, r):
    tree = cKDTree(src_xy)
    idx = tree.query_ball_point(dst_xy, r)
    vals = np.asarray(values)
    return np.array([vals[i].sum(axis=0) if len(i) else np.zeros(vals.shape[1:]) for i in idx])


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    ap.add_argument("--csv", default=r"C:\SMCData\parking_citations.csv")
    a = ap.parse_args()
    d = os.path.join(a.out, "tl")

    bf = gpd.read_file(os.path.join(d, "blockface_full.gpkg")).to_crs(FT)
    bf = bf[bf.geometry.notna() & ~bf.geometry.is_empty].copy()
    num = ["BLOCKFACE_LENGTH", "PARKING_SPACES", "TOTAL_SPACES", "PAID_SPACES", "RPZ_SPACES", "TL_SPACES",
           "UNRESTRICTED", "TOTAL_NOPARK", "TOTAL_ZONES", "PARKING_TIME_LIMIT"]
    for c in num:
        bf[c] = pd.to_numeric(bf[c], errors="coerce")
    bf[num[:-1]] = bf[num[:-1]].fillna(0)
    mid = bf.geometry.interpolate(0.5, normalized=True)
    bf["x"], bf["y"] = mid.x, mid.y
    xy = np.column_stack([bf.x, bf.y])
    midg = gpd.GeoDataFrame(bf[["OBJECTID"]], geometry=mid, crs=FT)

    # tract, Seattle flag, Community Reporting Area
    tr = gpd.read_file(os.path.join(a.out, "tracts.gpkg")).to_crs(FT)[["geoid", "geometry"]]
    tinfo = pd.read_csv(os.path.join(a.out, "tracts.csv"), dtype={"geoid": str}).set_index("geoid")
    j = gpd.sjoin(midg, tr, predicate="within", how="left")
    bf["geoid"] = j.groupby(level=0).geoid.first().reindex(bf.index).values
    bf = bf[bf.geoid.isin(tinfo.index[tinfo.in_seattle])].copy()
    xy = np.column_stack([bf.x, bf.y])
    midg = midg.loc[bf.index]
    cra = pd.read_csv(os.path.join(a.out, "tract_panel_rv.csv"), dtype={"geoid": str}).set_index("geoid").cra
    bf["cra"] = bf.geoid.map(cra).fillna("UNKNOWN")
    for c in ["pct_foreign_born", "pct_noncitizen", "pct_disability", "med_hh_income"]:
        bf["tract_" + c] = bf.geoid.map(tinfo[c])

    # local population by race/ethnicity, jobs, block-group income (1/4 mile)
    b = pd.read_parquet(os.path.join(d, "blocks.parquet"))
    bp = pts(b)
    acs = pd.read_parquet(os.path.join(d, "bg_acs.parquet")).set_index("bg")
    b["bg"] = b.block.str[:12]
    b["inc"] = b.bg.map(acs.bg_income)
    b["rent"] = b.bg.map(acs.bg_pct_renter)
    b["inc_w"] = np.where(b.inc.notna(), b["pop"], 0)
    b["rent_w"] = np.where(b.rent.notna(), b["pop"], 0)
    cols = ["pop", "hispanic", "nh_white", "nh_black", "nh_aian", "nh_asian", "nh_nhpi", "nh_multi",
            "jobs", "jobs_retail", "jobs_food", "inc_w", "rent_w"]
    vals = b[cols].to_numpy(float)
    extra = np.column_stack([(b.inc.fillna(0) * b.inc_w), (b.rent.fillna(0) * b.rent_w)])
    sums = radius_sum(np.column_stack([bp.geometry.x, bp.geometry.y]), np.column_stack([vals, extra]), xy, R_DEMO)
    S = pd.DataFrame(sums, columns=cols + ["inc_x", "rent_x"], index=bf.index)
    bf["loc_pop"] = S["pop"]
    for k in ["hispanic", "nh_white", "nh_black", "nh_aian", "nh_asian", "nh_nhpi", "nh_multi"]:
        bf[f"loc_pct_{k.replace('nh_', '')}"] = S[k] / S["pop"].replace(0, np.nan)
    bf["loc_pct_poc"] = 1 - bf.loc_pct_white
    bf["loc_jobs"], bf["loc_jobs_retail"], bf["loc_jobs_food"] = S.jobs, S.jobs_retail, S.jobs_food
    bf["loc_income"] = S.inc_x / S.inc_w.replace(0, np.nan)
    bf["loc_pct_renter"] = S.rent_x / S.rent_w.replace(0, np.nan)

    # businesses (1/8 mile)
    biz = pd.read_parquet(os.path.join(d, "business.parquet")).dropna(subset=["lat", "lon"])
    n = biz.BUSLIC_NAICS_CODE.astype(str).str[:3]
    biz["retail"] = n.str[:2].isin(["44", "45"]).astype(float)
    biz["food"] = n.eq("722").astype(float)
    biz["any"] = 1.0
    bz = pts(biz)
    bs = radius_sum(np.column_stack([bz.geometry.x, bz.geometry.y]), biz[["any", "retail", "food"]].to_numpy(), xy, R_BIZ)
    bf["biz_all"], bf["biz_retail"], bf["biz_food"] = bs[:, 0], bs[:, 1], bs[:, 2]

    # zoning (nearest zone within 150 ft), village, arterial class
    zn = gpd.read_file(os.path.join(d, "zoning.gpkg")).to_crs(FT)[["CATEGORY_DESC", "CLASS_DESC", "ZONING", "geometry"]]
    zj = gpd.sjoin_nearest(midg, zn, how="left", max_distance=150)
    zj = zj[~zj.index.duplicated()]
    bf["zone_cat"] = zj.CATEGORY_DESC.reindex(bf.index).fillna("none")
    bf["zone_class"] = zj.CLASS_DESC.reindex(bf.index).fillna("none")
    uv = gpd.read_file(os.path.join(d, "villages.gpkg")).to_crs(FT)[["UV_NAME", "TYPE_NAME", "geometry"]]
    vj = gpd.sjoin(midg, uv, predicate="within", how="left")
    vj = vj[~vj.index.duplicated()]
    bf["village"] = vj.TYPE_NAME.reindex(bf.index).fillna("outside")
    # Business Improvement Areas: property-owner assessment districts that fund and lobby for curb management.
    # The Seattle Tourism BIA is a hotel assessment over a large area, not a business district; it's excluded.
    bia = gpd.read_file(os.path.join(d, "bia.gpkg")).to_crs(FT)
    bia = bia[~bia.NAME.str.contains("Tourism", case=False)][["NAME", "geometry"]]
    bj = gpd.sjoin(midg, bia, predicate="within", how="left")
    bj = bj[~bj.index.duplicated()]
    bf["bia"] = bj.NAME.reindex(bf.index).fillna("none")
    bf["in_bia"] = (bf.bia != "none").astype(float)
    bf["dist_bia_ft"] = midg.geometry.distance(bia.geometry.union_all()).values
    st = pd.read_parquet(os.path.join(d, "streets.parquet")).drop_duplicates("COMPKEY").set_index("COMPKEY")
    bf["artclass"] = pd.to_numeric(bf.SEGKEY, errors="coerce").map(st.ARTCLASS).fillna(0).astype(int)
    bf["arterial"] = bf.artclass.map({0: "non-arterial", 1: "principal", 2: "minor", 3: "collector"}).fillna("other")

    # paid parking proximity
    paid = bf[bf.PAID_SPACES > 0]
    tree = cKDTree(np.column_stack([paid.x, paid.y]))
    bf["dist_paid_ft"] = tree.query(xy)[0]
    bf["paid_spaces_qmi"] = radius_sum(np.column_stack([paid.x, paid.y]), paid[["PAID_SPACES"]].to_numpy(), xy, R_DEMO)[:, 0]

    # regulation
    bf["has_tl"] = bf.TL_SPACES > 0
    bf["has_rpz"] = bf.RPZ_SPACES > 0
    bf["has_paid"] = bf.PAID_SPACES > 0
    bf["regime"] = np.select([bf.has_paid, bf.has_tl & ~bf.has_rpz, bf.has_rpz, bf.PARKING_SPACES > 0],
                             ["paid", "time_limit", "rpz", "unrestricted"], "no_parking")
    bf["tl_minutes"] = bf.PARKING_TIME_LIMIT.where(bf.has_tl)

    # ---- time-limit tickets matched to block faces
    t = pd.read_parquet(os.path.join(a.out, "tickets_mech.parquet"), columns=["citation_number", "mech", "core", "year",
                                                                               "when", "officer_id"])
    t = t[t.core & t.mech.eq("time_limit")]
    ll = pd.read_csv(a.csv, dtype=str, keep_default_na=False, usecols=["citation_number", "lat", "lon"])
    t = t.merge(ll, on="citation_number", how="left")
    t["lat"], t["lon"] = pd.to_numeric(t.lat, errors="coerce"), pd.to_numeric(t.lon, errors="coerce")
    t = t.dropna(subset=["lat", "lon"])
    tp = pts(t)
    tlbf = gpd.GeoDataFrame(bf.loc[bf.has_tl, ["OBJECTID"]], geometry=bf.loc[bf.has_tl].geometry, crs=FT)
    m = gpd.sjoin_nearest(tp, tlbf, how="left", max_distance=150, distance_col="dist_ft")
    m = m[~m.index.duplicated()]
    anybf = gpd.GeoDataFrame(bf[["OBJECTID", "regime"]], geometry=bf.geometry, crs=FT)
    m2 = gpd.sjoin_nearest(tp, anybf.rename(columns={"OBJECTID": "nearest_bf"}), how="left", max_distance=150)
    m2 = m2[~m2.index.duplicated()]
    t["tl_bf"] = m.OBJECTID.values
    t["tl_dist_ft"] = m.dist_ft.values
    t["nearest_regime"] = m2.regime.values
    pd.DataFrame(t.drop(columns=[])).to_parquet(os.path.join(d, "tl_tickets.parquet"))
    cnt = t.dropna(subset=["tl_bf"]).groupby("tl_bf").size()
    cnt45 = t[t.year.isin([2024, 2025])].dropna(subset=["tl_bf"]).groupby("tl_bf").size()
    bf["tl_tix"] = bf.OBJECTID.map(cnt).fillna(0)
    bf["tl_tix_2425"] = bf.OBJECTID.map(cnt45).fillna(0)
    pd.DataFrame(bf.drop(columns="geometry")).to_parquet(os.path.join(d, "blockfaces.parquet"))
    print(f"Seattle block faces {len(bf):,}; with time-limited spaces {bf.has_tl.sum():,} "
          f"({bf.TL_SPACES.sum():,.0f} spaces)")
    print(f"time-limit tickets with coordinates {len(t):,}; matched to a time-limit block face within 150 ft "
          f"{t.tl_bf.notna().mean():.1%}; nearest block face regime: "
          f"{t.nearest_regime.value_counts(normalize=True).round(3).to_dict()}")
    print(bf.regime.value_counts().to_string())
    print(bf.zone_cat.value_counts().to_string())
    print(bf.village.value_counts().to_string())
    print(bf.groupby("bia").agg(block_faces=("in_bia", "size"), time_limit=("has_tl", "sum")).to_string())


if __name__ == "__main__":
    main()
