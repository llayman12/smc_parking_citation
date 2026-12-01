"""Time-limited parking zones: (1) where they are, relative to neighbourhood demographics; (2) how hard they are
enforced. Block-face level, with confounders added in stages so it's visible what each one explains.

    python analysis/tl_analysis.py --out C:\\SMCData\\analysis

Needs tl/blockfaces.parquet and tl/tl_tickets.parquet (tl_build.py), tickets_mech.parquet, the CSV (lat/lon for
officer presence). Writes results_time_limit.md, tl_models.csv and figures/tl_*.png.

Part 1 (siting). Unit: Seattle block faces with curb parking that are neither paid nor RPZ. Outcome: the block
face is a time-limit zone (vs unrestricted). Logistic regression, errors clustered by tract.
Part 2 (enforcement). Unit: time-limit block faces. Outcome: time-limit tickets 2021-2025 (passenger vehicles and
vans, matched within 150 ft), exposure = time-limited spaces. Negative binomial, errors clustered by tract. Also:
any ticket at all in five years (logistic), and the rate given officer presence nearby (officer-hours with any
other ticket within 1/8 mile).
Stages: M0 demographics; M1 + income; M2 + land use (zoning, urban village, Business Improvement Area membership
and distance, retail/food businesses, jobs);
M3 + street & parking context (arterial class, distance to paid parking, paid spaces nearby, residential density,
block-face length; time-limit length in part 2); M4 = M3 + Community Reporting Area fixed effects.
Demographic effects are per 1 SD across the unit of analysis. Benjamini-Hochberg q-values across each part's
M3/M4 tests.
"""
import argparse, os, sys, warnings
import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests
from scipy.spatial import cKDTree
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from complaints_density import nb  # noqa: E402

warnings.filterwarnings("ignore")
MEAS = {"loc_pct_poc": "People of colour (1/4 mi)", "loc_pct_black": "Black (1/4 mi)",
        "loc_pct_hispanic": "Hispanic / Latino (1/4 mi)", "loc_pct_asian": "Asian (1/4 mi)",
        "tract_pct_foreign_born": "Foreign-born (tract)", "tract_pct_noncitizen": "Non-citizens (tract)",
        "tract_pct_disability": "Disability (tract)"}
STAGES = ["M0 demographics", "M1 + income", "M2 + land use", "M3 + street & parking", "M4 + area FE"]


def design(s, stage, part):
    X = []
    if stage >= 1:
        X.append(np.log(s.loc_income).rename("log_income"))
    if stage >= 2:
        X += [pd.get_dummies(s.zone_cat, prefix="zone", dtype=float).drop(columns="zone_Neighborhood Residential", errors="ignore"),
              pd.get_dummies(s.village, prefix="uv", dtype=float).drop(columns="uv_outside", errors="ignore"),
              np.log1p(s.biz_retail).rename("log_biz_retail"), np.log1p(s.biz_food).rename("log_biz_food"),
              np.log1p(s.loc_jobs).rename("log_jobs"),
              s.in_bia.rename("in_bia"), np.log1p(s.dist_bia_ft).rename("log_dist_bia")]
    if stage >= 3:
        X += [pd.get_dummies(s.arterial, prefix="art", dtype=float).drop(columns="art_non-arterial", errors="ignore"),
              np.log1p(s.dist_paid_ft).rename("log_dist_paid"), np.log1p(s.paid_spaces_qmi).rename("log_paid_near"),
              np.log1p(s.loc_pop).rename("log_pop_qmi"), np.log1p(s.BLOCKFACE_LENGTH).rename("log_length")]
        if part == 2:
            X.append(pd.get_dummies(s.tl_len, prefix="limit", dtype=float).drop(columns="limit_2h", errors="ignore"))
    if stage >= 4:
        fe = pd.get_dummies(s.cra, prefix="cra", dtype=float)
        X.append(fe.loc[:, (fe.sum() >= 3)].iloc[:, 1:])
    X = pd.concat(X, axis=1) if X else pd.DataFrame(index=s.index)
    X = X.loc[:, X.std() > 0]
    # indicator columns with very few 1s (rare zones, villages, limits) make fits unstable; drop them
    binary = [c for c in X.columns if set(np.unique(X[c].dropna())) <= {0.0, 1.0}]
    sparse = [c for c in binary if X[c].sum() < 20 and not c.startswith("cra_")]
    return X.drop(columns=sparse)


def logit(y, X, groups):
    Z = sm.add_constant(X, has_constant="add").astype(float)
    m = sm.GLM(y.astype(float), Z, family=sm.families.Binomial()).fit(cov_type="cluster", cov_kwds={"groups": groups})
    return m


def eff(m, term="z"):
    ci = np.exp(m.conf_int().loc[term])
    return np.exp(m.params[term]), ci[0], ci[1], m.pvalues[term]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    ap.add_argument("--csv", default=r"C:\SMCData\parking_citations.csv")
    a = ap.parse_args()
    d = os.path.join(a.out, "tl")
    bf = pd.read_parquet(os.path.join(d, "blockfaces.parquet"))
    tix = pd.read_parquet(os.path.join(d, "tl_tickets.parquet"))
    rows, md = [], []

    # ================= Part 1: siting =================
    u = bf[bf.regime.isin(["time_limit", "unrestricted"])].dropna(subset=["loc_pct_poc", "loc_income"]).copy()
    u = u[u.loc_pop > 0]
    u["y"] = (u.regime == "time_limit").astype(int)
    g1 = u.geoid.astype("category").cat.codes
    for mcol in MEAS:
        s = u.dropna(subset=[mcol])
        z = ((s[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
        for k, st in enumerate(STAGES):
            try:
                m = logit(s.y, pd.concat([z, design(s, k, 1)], axis=1), s.geoid.astype("category").cat.codes)
                rows.append(("1 siting", "time-limit vs unrestricted", mcol, st, len(s), *eff(m)))
            except Exception as ex:
                rows.append(("1 siting", "time-limit vs unrestricted", mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))

    # descriptive: share of block faces that are time-limit, by local-POC quintile within zoning groups
    u["q_poc"] = pd.qcut(u.loc_pct_poc, 5, labels=["Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    u["zone_grp"] = np.select([u.zone_cat.isin(["Neighborhood Commercial", "Commercial", "Seattle Mixed", "Downtown"]),
                               u.zone_cat.isin(["Lowrise Multi-Family", "High-Density Multi-Family"]),
                               u.zone_cat.eq("Neighborhood Residential")],
                              ["commercial / mixed", "multifamily", "single-family"], "industrial / institutional")
    share = u.pivot_table(index="zone_grp", columns="q_poc", values="y", aggfunc="mean", observed=True) * 100
    nblk = u.pivot_table(index="zone_grp", columns="q_poc", values="y", aggfunc="size", observed=True)
    allq = u.groupby("q_poc", observed=True).y.mean() * 100
    share.loc["all block faces"] = allq

    # population exposure: residents within 1/4 mile of a time-limit block face, by group
    b = pd.read_parquet(os.path.join(d, "blocks.parquet"))
    bp = gpd.GeoDataFrame(b, geometry=gpd.points_from_xy(b.lon, b.lat), crs=4326).to_crs(2926)
    sea_x = bf[["x", "y"]].to_numpy()
    inside = cKDTree(sea_x).query(np.column_stack([bp.geometry.x, bp.geometry.y]))[0] < 300   # Seattle blocks
    tlx = bf.loc[bf.regime == "time_limit", ["x", "y"]].to_numpy()
    near = cKDTree(tlx).query(np.column_stack([bp.geometry.x, bp.geometry.y]))[0] <= 1320
    bb = b[inside].assign(near=near[inside])
    grp = {"All residents": "pop", "White (non-Hispanic)": "nh_white", "Black": "nh_black", "Hispanic / Latino": "hispanic",
           "Asian": "nh_asian", "AIAN": "nh_aian", "NHPI": "nh_nhpi", "Two or more": "nh_multi"}
    expo = pd.DataFrame({"residents": {k: bb[v].sum() for k, v in grp.items()},
                         "within 1/4 mi of a time-limit block face": {k: bb.loc[bb.near, v].sum() / bb[v].sum() for k, v in grp.items()}})

    # ================= Part 2: enforcement =================
    e = bf[(bf.regime == "time_limit") & (bf.TL_SPACES > 0)].dropna(subset=["loc_pct_poc", "loc_income"]).copy()
    e["tl_len"] = pd.cut(e.tl_minutes.fillna(120), [0, 90, 150, 100000], labels=["1h or less", "2h", "3h+"]).astype(str)
    e["any_tix"] = (e.tl_tix > 0).astype(int)
    # officer presence within 1/8 mile: distinct officer-hours with any OTHER (non-time-limit) ticket, 2021-2025
    t = pd.read_parquet(os.path.join(a.out, "tickets_mech.parquet"), columns=["citation_number", "mech", "year", "when",
                                                                               "officer_id", "citing_agency", "geoid_tract"])
    t = t[t.year.between(2021, 2025) & t.mech.ne("time_limit") & t.officer_id.ne("")]
    ll = pd.read_csv(a.csv, dtype=str, keep_default_na=False, usecols=["citation_number", "lat", "lon"])
    t = t.merge(ll, on="citation_number")
    t["lat"], t["lon"] = pd.to_numeric(t.lat, errors="coerce"), pd.to_numeric(t.lon, errors="coerce")
    t = t.dropna(subset=["lat", "lon"])
    tp = gpd.GeoDataFrame(t, geometry=gpd.points_from_xy(t.lon, t.lat), crs=4326).to_crs(2926)
    oh = pd.factorize(t.officer_id + "|" + t.when.dt.strftime("%Y-%m-%d %H"))[0]
    tree = cKDTree(np.column_stack([tp.geometry.x, tp.geometry.y]))
    idx = tree.query_ball_point(e[["x", "y"]].to_numpy(), 660)
    e["presence"] = [len(np.unique(oh[i])) if len(i) else 0 for i in idx]
    e2 = e[e.presence > 0]

    for mcol in MEAS:
        s = e.dropna(subset=[mcol])
        z = ((s[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
        cl = s.geoid.astype("category").cat.codes
        for k, st in enumerate(STAGES):
            X = pd.concat([z, design(s, k, 2)], axis=1)
            for label, fn in [("tickets per TL space", lambda: nb(s.tl_tix, X, s.TL_SPACES, cl)),
                              ("tickets per TL space, 2024-25", lambda: nb(s.tl_tix_2425, X, s.TL_SPACES, cl)),
                              ("commercial outside BIAs: tickets per TL space", "Commercial / mixed-use zones outside BIAs: tickets per TL space"),
                           ("any ticket in 5 years", lambda: logit(s.any_tix, X, cl))]:
                try:
                    rows.append(("2 enforcement", label, mcol, st, len(s), *eff(fn())))
                except Exception:
                    rows.append(("2 enforcement", label, mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))
            if k in (3, 4):
                s2 = e2.dropna(subset=[mcol])
                z2 = ((s2[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
                X2 = pd.concat([z2, design(s2, k, 2), np.log(s2.TL_SPACES).rename("log_tl_spaces")], axis=1)
                try:
                    rows.append(("2 enforcement", "tickets given officer presence", mcol, st, len(s2),
                                 *eff(nb(s2.tl_tix, X2, s2.presence, s2.geoid.astype("category").cat.codes))))
                except Exception:
                    rows.append(("2 enforcement", "tickets given officer presence", mcol, st, len(s2), np.nan, np.nan, np.nan, np.nan))
                try:   # is officer presence itself different?
                    X3 = pd.concat([z, design(s, k, 2)], axis=1)
                    rows.append(("2 enforcement", "officer presence nearby", mcol, st, len(s),
                                 *eff(nb(s.presence, X3, pd.Series(1.0, index=s.index), cl))))
                except Exception:
                    rows.append(("2 enforcement", "officer presence nearby", mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))

    # ---- commercial / mixed zones only (where most time limits are): siting and enforcement, M3 and M4
    comm = ["Neighborhood Commercial", "Commercial", "Seattle Mixed", "Downtown"]
    uc = u[u.zone_cat.isin(comm)]
    ec = e[e.zone_cat.isin(comm)]
    for mcol in MEAS:
        for k in (1, 2, 3):   # area fixed effects separate perfectly in the smaller commercial sample
            st = STAGES[k]
            s = uc.dropna(subset=[mcol])
            z = ((s[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
            try:
                m = logit(s.y, pd.concat([z, design(s, k, 1)], axis=1), s.geoid.astype("category").cat.codes)
                rows.append(("1 siting", "commercial zones: time-limit vs unrestricted", mcol, st, len(s), *eff(m)))
            except Exception:
                rows.append(("1 siting", "commercial zones: time-limit vs unrestricted", mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))
            s = ec.dropna(subset=[mcol])
            z = ((s[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
            try:
                m = nb(s.tl_tix, pd.concat([z, design(s, k, 2)], axis=1), s.TL_SPACES, s.geoid.astype("category").cat.codes)
                rows.append(("2 enforcement", "commercial zones: tickets per TL space", mcol, st, len(s), *eff(m)))
            except Exception:
                rows.append(("2 enforcement", "commercial zones: tickets per TL space", mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))

    # ---- commercial / mixed zones outside Business Improvement Areas (no organised district to request limits)
    ucn, ecn = uc[uc.in_bia == 0], ec[ec.in_bia == 0]
    for mcol in MEAS:
        for k in (1, 2, 3):
            st = STAGES[k]
            s = ucn.dropna(subset=[mcol])
            z = ((s[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
            try:
                m = logit(s.y, pd.concat([z, design(s, k, 1)], axis=1), s.geoid.astype("category").cat.codes)
                rows.append(("1 siting", "commercial outside BIAs: time-limit vs unrestricted", mcol, st, len(s), *eff(m)))
            except Exception:
                rows.append(("1 siting", "commercial outside BIAs: time-limit vs unrestricted", mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))
            s = ecn.dropna(subset=[mcol])
            z = ((s[mcol] - s[mcol].mean()) / s[mcol].std()).rename("z")
            try:
                m = nb(s.tl_tix, pd.concat([z, design(s, k, 2)], axis=1), s.TL_SPACES, s.geoid.astype("category").cat.codes)
                rows.append(("2 enforcement", "commercial outside BIAs: tickets per TL space", mcol, st, len(s), *eff(m)))
            except Exception:
                rows.append(("2 enforcement", "commercial outside BIAs: tickets per TL space", mcol, st, len(s), np.nan, np.nan, np.nan, np.nan))

    res = pd.DataFrame(rows, columns=["part", "outcome", "measure", "stage", "n", "ratio", "lo", "hi", "p"])
    res["q"] = np.nan
    for part, g in res[res.stage.str[:2].isin(["M3", "M4"])].groupby("part"):
        ok = g.p.notna()
        res.loc[g.index[ok], "q"] = multipletests(g.p[ok], method="fdr_bh")[1]
    res.to_csv(os.path.join(a.out, "tl_models.csv"), index=False)

    # ---- enforcement descriptive by local-POC quintile
    e["q_poc"] = pd.qcut(e.loc_pct_poc, 5, labels=["Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    ge = e.groupby("q_poc", observed=True)
    edesc = pd.DataFrame({"block faces": ge.size(), "TL spaces": ge.TL_SPACES.sum(),
                          "tickets / space / yr": ge.tl_tix.sum() / ge.TL_SPACES.sum() / 5,
                          "share with no ticket in 5 yrs": 1 - ge.any_tix.mean(),
                          "median officer-hours nearby": ge.presence.median(),
                          "share commercial-zoned": ge.zone_cat.apply(lambda z: z.isin(["Neighborhood Commercial", "Commercial", "Seattle Mixed", "Downtown"]).mean()),
                          "median retail+food businesses (1/8 mi)": ge.apply(lambda x: (x.biz_retail + x.biz_food).median()),
                          "share in a BIA": ge.in_bia.mean(),
                          "share 2h limit": ge.tl_len.apply(lambda x: (x == "2h").mean())})

    # ---- confounder balance for siting: how the confounders differ by local POC (part 1 universe)
    bal = u.groupby("q_poc", observed=True).agg(
        block_faces=("y", "size"), pct_time_limit=("y", "mean"), median_income=("loc_income", "median"),
        commercial_zoned=("zone_grp", lambda z: (z == "commercial / mixed").mean()),
        in_urban_village=("village", lambda v: (v != "outside").mean()),
        in_bia=("in_bia", "mean"),
        median_retail_food_biz=("biz_retail", "median"), arterial=("arterial", lambda x: (x != "non-arterial").mean()),
        median_dist_paid_ft=("dist_paid_ft", "median"))

    # ---- Business Improvement Areas: time-limit share of commercial block faces, inside vs outside, by quintile
    ucq = u[u.zone_grp == "commercial / mixed"].assign(where=lambda x: np.where(x.in_bia == 1, "inside a BIA", "outside BIAs"))
    biashare = ucq.pivot_table(index="where", columns="q_poc", values="y", aggfunc="mean", observed=True) * 100
    bian = ucq.pivot_table(index="where", columns="q_poc", values="y", aggfunc="size", observed=True)
    biatab = bf[bf.bia != "none"].groupby("bia").agg(block_faces=("in_bia", "size"), time_limit=("has_tl", "sum"),
                                                     paid=("has_paid", "sum"), local_pct_poc=("loc_pct_poc", "median"))

    # ---- write-up
    def tbl(part, outcome, stages=STAGES):
        r = res[(res.part == part) & (res.outcome == outcome)].copy()
        r["cell"] = r.apply(lambda x: "" if pd.isna(x.ratio) else
                            (f"**{x.ratio:.2f}**" if (x.q < .05) else f"{x.ratio:.2f}") + f" ({x.lo:.2f}–{x.hi:.2f})", axis=1)
        w = r.pivot(index="measure", columns="stage", values="cell").reindex(index=list(MEAS), columns=[s for s in stages if s in r.stage.unique()])
        w.index = [MEAS[m] for m in w.index]
        n = int(r.n.max()) if len(r) else 0
        return w.to_markdown(), n

    md = ["# Time-limited parking: where it is, and how hard it's enforced", "",
          "Block-face level. Local demographics are 2020 Census counts within 1/4 mile of the block face's midpoint; "
          "income is the population-weighted ACS block-group median in the same radius; foreign-born, non-citizen and "
          "disability shares are tract-level ACS. Effects are per 1 SD. Confounders are added in stages (see "
          "`tl_analysis.py`). **Bold** = Benjamini–Hochberg q < 0.05 among the M3/M4 tests of that part; "
          "other cells aren't adjusted for multiple testing. Errors clustered by tract.", "",
          "## Part 1. Where time-limit zones are", "",
          f"Universe: {len(u):,} Seattle block faces with curb parking that are neither paid nor RPZ; "
          f"{u.y.sum():,} ({u.y.mean():.1%}) are time-limit zones.", "",
          "### Share of block faces that are time-limit zones (%), by local share of residents of colour", "",
          share.round(1).to_markdown(), "", "Block faces per cell:", "", nblk.to_markdown(), "",
          "### How the confounders differ across the same quintiles", "", bal.round(3).to_markdown(), "",
          "### Odds ratio of being a time-limit zone, per 1 SD", ""]
    w, n = tbl("1 siting", "time-limit vs unrestricted")
    wc, nc = tbl("1 siting", "commercial zones: time-limit vs unrestricted")
    md += [w, "", f"### Commercial / mixed-use zones only (odds ratio, per 1 SD; n = {nc:,} block faces)", "", wc, "",
           "### Business Improvement Areas", "",
           "BIAs are property-owner assessment districts that fund and advocate for their business district, curb "
           "management included. The hotel-only Seattle Tourism BIA is excluded. BIA membership and distance are in "
           "M2 onward.", "", biatab.round(3).to_markdown(), "",
           "Commercial / mixed block faces that are time-limited (%), inside vs outside BIAs:", "",
           biashare.round(1).to_markdown(), "", "Block faces per cell:", "", bian.to_markdown(), ""]
    wn, nn = tbl("1 siting", "commercial outside BIAs: time-limit vs unrestricted")
    md += [f"### Commercial / mixed-use zones outside BIAs (odds ratio, per 1 SD; n = {nn:,} block faces)", "", wn, "",
           "### Residents living within 1/4 mile of a time-limit block face", "",
           expo.assign(**{"within 1/4 mi of a time-limit block face": expo.iloc[:, 1].map("{:.1%}".format),
                          "residents": expo.residents.map("{:,.0f}".format)}).to_markdown(), "",
           "## Part 2. How hard time limits are enforced", "",
           f"Universe: {len(e):,} time-limit block faces ({e.TL_SPACES.sum():,.0f} spaces). Time-limit tickets "
           f"2021–2025 matched within 150 ft: {int(e.tl_tix.sum()):,} "
           f"({tix.tl_bf.notna().mean():.1%} of time-limit tickets with coordinates).", "",
           "### By local share of residents of colour", "", edesc.round(3).to_markdown(), ""]
    for outcome, title in [("tickets per TL space", "Tickets per time-limited space (rate ratio, per 1 SD)"),
                           ("tickets per TL space, 2024-25", "Same, 2024–2025 only (inventory closer to current)"),
                           ("commercial zones: tickets per TL space", "Commercial / mixed-use zones only: tickets per TL space"),
                           ("any ticket in 5 years", "Any time-limit ticket in five years (odds ratio)"),
                           ("officer presence nearby", "Officer-hours nearby, any other ticket type (rate ratio)"),
                           ("tickets given officer presence", "Tickets per officer-hour nearby (rate ratio)")]:
        w, n = tbl("2 enforcement", outcome)
        md += [f"### {title}", "", f"n = {n:,} block faces", "", w, ""]
    open(os.path.join(a.out, "results_time_limit.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")

    # ---- figures
    fig, axes = plt.subplots(1, 2, figsize=(15, 5), sharey=True)
    for ax, (part, outcome, title) in zip(axes, [("1 siting", "time-limit vs unrestricted", "Siting: odds of time-limit zone"),
                                                 ("2 enforcement", "tickets per TL space", "Enforcement: tickets per TL space")]):
        for j, mcol in enumerate(["loc_pct_poc", "loc_pct_black", "loc_pct_hispanic", "loc_pct_asian", "tract_pct_foreign_born"]):
            r = res[(res.part == part) & (res.outcome == outcome) & (res.measure == mcol)].set_index("stage").reindex(STAGES)
            xs = np.arange(len(STAGES)) + (j - 2) * .12
            ax.errorbar(xs, r.ratio, yerr=[r.ratio - r.lo, r.hi - r.ratio], fmt="o", ms=4, capsize=2, label=MEAS[mcol])
        ax.axhline(1, color="grey", lw=.8); ax.set_yscale("log"); ax.set_title(title + " (per 1 SD)")
        ax.set_xticks(range(len(STAGES))); ax.set_xticklabels(STAGES, rotation=20, fontsize=8)
    axes[1].legend(fontsize=7)
    fig.tight_layout(); fig.savefig(os.path.join(a.out, "figures", "tl_stages.png"), dpi=130); plt.close(fig)
    print("\n".join(md))


if __name__ == "__main__":
    main()
