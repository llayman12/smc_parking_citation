"""Second pass: (1) 72-hour and complaint-driven enforcement, using resident service requests as the
complaint denominator; (2) how much of each demographic gap survives different ways of accounting for
neighbourhood density.

    python analysis/complaints_density.py --out C:\\SMCData\\analysis

Needs tract_panel.csv (tract_analysis.py), csr_parking.parquet / csr_by_tract.csv (fetch_csr.py),
tracts.gpkg, and the citations CSV. Writes results_72hr_density.md and figures/72hr_*.png, density_*.png.

Density is handled five ways, and the race / income coefficients are reported for each (a
"specification curve"): nothing; flexible splines of residential and job density; + curb mix;
+ Community Reporting Area fixed effects (compare tracts only with neighbours in the same area);
dropping the densest job centres. Errors are clustered by Community Reporting Area throughout, which
also allows for spatial dependence between neighbouring tracts.
"""
import argparse, os, sys, warnings
import numpy as np
import pandas as pd
import geopandas as gpd
import statsmodels.api as sm
from patsy import dmatrix
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tract_analysis import load, CATS  # noqa: E402

warnings.filterwarnings("ignore")
Y72 = range(2022, 2026)   # 72-hour enforcement and complaint intake were suspended for most of 2020-21
YALL = range(2021, 2026)


def nb(y, X, exposure, groups):
    """NB2 with exposure offset and cluster-robust errors. Starts from a Poisson fit and tries several
    optimisers, keeping the first that converges with finite standard errors (BFGS alone sometimes stopped
    early and returned 0–inf intervals)."""
    X = sm.add_constant(X, has_constant="add").astype(float)
    y = np.asarray(y, dtype=float)
    kw = {"cov_type": "cluster", "cov_kwds": {"groups": np.asarray(groups)}}
    start = sm.GLM(y, X, family=sm.families.Poisson(), exposure=exposure).fit().params
    start = np.append(start.values, 0.5)
    last = None
    for method, it in (("newton", 200), ("bfgs", 2000), ("lbfgs", 5000), ("nm", 20000)):
        try:
            m = sm.NegativeBinomial(y, X, exposure=exposure).fit(start_params=start, method=method, maxiter=it,
                                                                 disp=0, **kw)
        except Exception:
            continue
        last = m
        se = np.asarray(m.bse)
        if m.mle_retvals.get("converged", True) and np.all(np.isfinite(se)) and se[:-1].max() < 10:
            return m
    if last is None:
        raise RuntimeError("negative binomial did not fit")
    raise RuntimeError("negative binomial did not converge")


def irr(m, terms):
    ci = np.exp(m.conf_int())
    return {t: (np.exp(m.params[t]), ci.loc[t, 0], ci.loc[t, 1], m.pvalues[t]) for t in terms if t in m.params}


def splines(s, cols, df=3):
    """Natural cubic regression splines. Each cr() basis sums to 1, i.e. duplicates the intercept, so the
    first column of each is dropped (otherwise the design is rank-deficient and fits become fragile)."""
    parts = [dmatrix(f"cr(x, df={df}) - 1", {"x": s[c]}, return_type="dataframe")
             .set_axis([f"{c}_s{i}" for i in range(df)], axis=1).iloc[:, 1:] for c in cols]
    return pd.concat(parts, axis=1).set_index(s.index)


def fe(s, col):
    d = pd.get_dummies(s[col], prefix="cra", drop_first=True, dtype=float)
    return d.loc[:, d.sum() >= 2]   # areas with one tract only add a perfectly fitted dummy


def spec_curve(p, outcome, exposure, demo):
    """Race/income IRRs under each density specification."""
    s = p[(p[exposure] > 0)].dropna(subset=demo + ["log_pop_density", "log_jobs_density"])
    dens = splines(s, ["log_pop_density", "log_jobs_density"])
    curb = s[["paid_share", "rpz_share"]]
    specs = {
        "1 demographics only": s[demo],
        "2 + density splines": pd.concat([s[demo], dens], axis=1),
        "3 + density + curb mix": pd.concat([s[demo], dens, curb], axis=1),
        "4 + renter share": pd.concat([s[demo], dens, curb, s[["renter_10pp"]]], axis=1),
        "5 + neighbourhood FE": pd.concat([s[demo], dens, curb, fe(s, "cra")], axis=1),
    }
    rows = []
    for name, X in specs.items():
        try:
            m = nb(s[outcome], X, s[exposure], s.cra.cat.codes if hasattr(s.cra, "cat") else s.cra.factorize()[0])
            for t, v in irr(m, demo).items():
                rows.append((name, len(s), t, *v))
        except Exception as e:
            rows.append((name, len(s), "error", np.nan, np.nan, np.nan, str(e)[:60]))
    # drop the densest job centres (downtown, SLU, U District, ...) and re-run spec 3
    cut = s.job_density.quantile(0.9)
    r = s[s.job_density < cut]
    X = pd.concat([r[demo], splines(r, ["log_pop_density", "log_jobs_density"]), r[["paid_share", "rpz_share"]]], axis=1)
    try:
        m = nb(r[outcome], X, r[exposure], r.cra.factorize()[0])
        for t, v in irr(m, demo).items():
            rows.append(("6 spec 3 without top-10% job density", len(r), t, *v))
    except Exception as e:
        rows.append(("6 spec 3 without top-10% job density", len(r), "error", np.nan, np.nan, np.nan, str(e)[:60]))
    return pd.DataFrame(rows, columns=["spec", "tracts", "term", "IRR", "lo", "hi", "p"])


def stratified(p, outcome, exposure, by="pct_poc", nq=4):
    """Within density cells (quartiles of residential x job density), the mean log rate of the top half of
    `by` minus the bottom half, each tract weighted equally, averaged over cells (weighted by tracts).
    Returns the rate ratio and the leftover job-density imbalance (ratio, top half vs bottom half), which
    shows how well the cells hold density fixed. Pooling raw counts instead lets a few high-volume
    commercial tracts dominate each cell; terciles leave the higher-POC half with ~37% more jobs per sq mi."""
    s = p[p[exposure] > 0].copy()
    s["r"] = np.log((s[outcome] + 0.5) / s[exposure])
    s["cell"] = (pd.qcut(s.pop_density, nq, labels=False).astype(str) + "-" +
                 pd.qcut(s.job_density, nq, labels=False).astype(str))
    d, jd, w = [], [], []
    for _, g in s.groupby("cell"):
        if len(g) < 4:
            continue
        hi = g[by] >= g[by].median()
        if hi.all() or (~hi).all():
            continue
        d.append(g.r[hi].mean() - g.r[~hi].mean())
        jd.append(np.log1p(g.job_density[hi]).mean() - np.log1p(g.job_density[~hi]).mean())
        w.append(len(g))
    return np.exp(np.average(d, weights=w)), np.exp(np.average(jd, weights=w))


def fmt(df):
    out = ["| specification | tracts | term | IRR | 95% CI | p |", "|---|---|---|---|---|---|"]
    for r in df.itertuples():
        out.append(f"| {r.spec} | {r.tracts} | {r.term} | {r.IRR:.2f} | {r.lo:.2f}–{r.hi:.2f} | "
                   + (f"{r.p:.3g}" if isinstance(r.p, float) else str(r.p)) + " |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=r"C:\SMCData\parking_citations.csv")
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    figs = os.path.join(a.out, "figures")

    p = pd.read_csv(os.path.join(a.out, "tract_panel.csv"), dtype={"geoid": str}).set_index("geoid")
    csr = pd.read_parquet(os.path.join(a.out, "csr_parking.parquet"))
    df = load(a.csv)
    df = df[df.geoid_tract.isin(p.index)]

    # neighbourhood = the Community Reporting Area most of a tract's service requests are filed under
    cra = csr.dropna(subset=["geoid"]).groupby("geoid").community_reporting_area.agg(
        lambda s: s.dropna().mode().iloc[0] if s.notna().any() else "UNKNOWN")
    p["cra"] = cra.reindex(p.index).fillna("UNKNOWN")

    # ---- 72-hour panel (2022-2025)
    h = df[(df.cat == "72hr") & df.year.isin(Y72)]
    c72 = csr[(csr.kind == "72hr") & csr.year.isin(Y72)]
    cpk = csr[(csr.kind == "parking") & csr.year.isin(Y72)]
    p["t72"] = h.groupby("geoid_tract").size()
    p["t72_complaint"] = h[h.complaint].groupby("geoid_tract").size()
    p["t72_patrol"] = h[~h.complaint].groupby("geoid_tract").size()
    p["csr72"] = c72.groupby("geoid").size()
    p["csr_parking"] = cpk.groupby("geoid").size()
    w = df[df.year.isin(Y72)]
    p["complaint_tix"] = w[w.complaint].groupby("geoid_tract").size()
    p["complaint_tix_non72"] = w[w.complaint & (w.cat != "72hr")].groupby("geoid_tract").size()
    p["total_2225"] = w.groupby("geoid_tract").size()
    for c in ["t72", "t72_complaint", "t72_patrol", "csr72", "csr_parking", "complaint_tix", "complaint_tix_non72", "total_2225"]:
        p[c] = p[c].fillna(0)

    p = p[(p["pop"] > 0) & (p.spaces > 0)].copy()
    p["poc_10pp"] = p.pct_poc * 10
    p["log_income"] = np.log(p.med_hh_income)
    p["log_jobs_density"] = np.log1p(p.job_density)
    p["log_pop_density"] = np.log1p(p.pop_density)
    p["paid_share"] = p.paid_spaces / p.spaces
    p["rpz_share"] = p.rpz_spaces / p.spaces
    p["renter_10pp"] = p.pct_renter * 10
    p["cra"] = p.cra.astype("category")
    ny = len(Y72)
    demo = ["poc_10pp", "log_income"]

    md = ["# 72-hour rule, complaints, and neighbourhood density", "",
          f"Tickets {YALL.start}–{YALL.stop - 1} (all categories) and {Y72.start}–{Y72.stop - 1} (72-hour and "
          "complaint analyses: 72-hour enforcement and complaint intake were largely suspended in 2020–21). "
          f"{len(p)} Seattle tracts in {p.cra.nunique()} Community Reporting Areas.", ""]

    # ---- 1. the 72-hour pipeline
    tot72, totc = len(h), len(c72)
    md += ["## 1. The 72-hour pipeline", "",
           f"- Resident 72-hour / abandoned-vehicle requests {Y72.start}–{Y72.stop - 1}: {totc:,} "
           f"({c72.geoid.notna().mean():.1%} located in a tract)",
           f"- 72-hour tickets: {tot72:,}, so about **{tot72 / totc:.1%}** of requests end in a ticket "
           "(a request can be closed without a ticket when the car moves, is already gone, or is a duplicate)",
           f"- Marked as complaint-driven on the ticket: {h.complaint.mean():.1%}; carrying an impound note: "
           f"{h.public_comments.str.upper().str.contains('IMPOUND').mean():.1%}",
           f"- Officers writing 72-hour tickets: {h.officer_id.nunique()}; the top 5 wrote "
           f"{h.officer_id.value_counts().head(5).sum() / tot72:.0%}", ""]
    byoff = h.groupby("officer_id").complaint.agg(["size", "mean"])
    byoff = byoff[byoff["size"] >= 100]
    md += [f"Complaint marking is an officer habit as much as a fact: among officers with 100+ 72-hour tickets, "
           f"the share marked 'complaint' ranges from {byoff['mean'].min():.0%} to {byoff['mean'].max():.0%} "
           f"(median {byoff['mean'].median():.0%}). So 'patrol' 72-hour tickets include many unmarked complaint "
           "responses, and the split below is indicative only.", ""]

    # quintile table
    p["q_poc"] = pd.qcut(p.pct_poc, 5, labels=["Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    p["q_inc"] = pd.qcut(p.med_hh_income.rank(method="first"), 5, labels=["Q1 (lowest)", "Q2", "Q3", "Q4", "Q5 (highest)"])
    for q, name in [("q_poc", "share people of colour"), ("q_inc", "median household income")]:
        g = p.groupby(q, observed=True)
        t = pd.DataFrame({
            "tracts": g.size(),
            "72hr_requests_per_1k_spaces_yr": g.csr72.sum() / g.spaces.sum() / ny * 1000,
            "72hr_requests_per_1k_residents_yr": g.csr72.sum() / g["pop"].sum() / ny * 1000,
            "72hr_tickets_per_1k_spaces_yr": g.t72.sum() / g.spaces.sum() / ny * 1000,
            "tickets_per_100_requests": g.t72.sum() / g.csr72.sum() * 100,
            "share_marked_complaint": g.t72_complaint.sum() / g.t72.sum(),
            "parking_requests_per_1k_spaces_yr": g.csr_parking.sum() / g.spaces.sum() / ny * 1000,
            "complaint_tickets_non72_per_100_parking_requests": g.complaint_tix_non72.sum() / g.csr_parking.sum() * 100,
        })
        md += [f"### By quintile of {name}", "", t.round(2).to_markdown(), ""]

    # models for the pipeline stages
    md += ["### Models (spec 3: demographics + density splines + curb mix; errors clustered by area)", "",
           "| stage | outcome / exposure | term | IRR | 95% CI | p |", "|---|---|---|---|---|---|"]
    stages = [("Complaints filed", "csr72", "spaces"),
              ("Tickets per curb space", "t72", "spaces"),
              ("Tickets per complaint", "t72", "csr72"),
              ("  complaint-marked tickets per complaint", "t72_complaint", "csr72"),
              ("  unmarked ('patrol') tickets per curb space", "t72_patrol", "spaces"),
              ("Parking-enforcement requests filed", "csr_parking", "spaces"),
              ("Complaint-marked non-72h tickets per parking request", "complaint_tix_non72", "csr_parking")]
    stage_rows = []
    for label, y, e in stages:
        s = p[p[e] > 0].dropna(subset=demo)
        X = pd.concat([s[demo], splines(s, ["log_pop_density", "log_jobs_density"]), s[["paid_share", "rpz_share"]]], axis=1)
        try:
            m = nb(s[y], X, s[e], s.cra.cat.codes)
            for t, v in irr(m, demo).items():
                md.append(f"| {label} | `{y}` / `{e}` | {t} | {v[0]:.2f} | {v[1]:.2f}–{v[2]:.2f} | {v[3]:.3g} |")
                stage_rows.append((label, t, *v))
        except Exception as ex:
            md.append(f"| {label} | `{y}` / `{e}` | error | {str(ex)[:50]} | | |")
    md.append("")

    # ---- 2. density: specification curves
    md += ["## 2. How much of each gap survives accounting for density", "",
           "Each row re-estimates the same outcome with a different way of handling density. IRR per 10 points "
           "more residents of colour (`poc_10pp`) and per e-fold of median income (`log_income`), both in the "
           "same model. Spec 4 adds renter share, which may be a pathway rather than a confounder. Spec 5 compares "
           "tracts only with others in the same Community Reporting Area. Errors clustered by area.", ""]
    curves = {}
    targets = [("All tickets", "total", "spaces"), ("Expired tabs", "tabs", "spaces"),
               ("72-hour", "t72", "spaces"), ("72-hour per complaint", "t72", "csr72"),
               ("Safety (hydrant, driveway, crosswalk...)", "safety", "spaces"),
               ("Posted signs", "posted_signs", "spaces"), ("Paid parking", "paid", "paid_spaces"),
               ("RPZ", "rpz", "rpz_spaces")]
    for label, y, e in targets:
        c = spec_curve(p, y, e, demo)
        curves[label] = c
        md += [f"### {label} (`{y}` per `{e}`)", "", fmt(c), ""]

    # stratified, model-free check
    md += ["### Model-free check: within density cells", "",
           "Tracts grouped into 16 cells (quartiles of residential density x job density). Within each cell, "
           "the mean log rate of the more-POC half is compared with the less-POC half (each tract counts "
           "equally), then averaged over cells. 1.00 = no difference among tracts of similar density. The last "
           "column is the job-density ratio left between the halves; near 1 means the cells hold density fixed.", "",
           "| outcome | rate ratio, higher- vs lower-POC half | lower- vs higher-income half | leftover job-density ratio (POC split) |",
           "|---|---|---|---|"]
    p["neg_income"] = -p.med_hh_income
    for label, y, e in targets:
        r1, j1 = stratified(p, y, e, "pct_poc")
        r2, _ = stratified(p.dropna(subset=["med_hh_income"]), y, e, "neg_income")
        md.append(f"| {label} | {r1:.2f} | {r2:.2f} | {j1:.2f} |")
    md.append("")

    # ---- figures
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.5), sharey=True)
    for ax, term, title in zip(axes, demo, ["per +10 pts residents of colour", "per e-fold median income"]):
        ylab, ys = [], 0
        for label, c in curves.items():
            r = c[c.term == term].reset_index(drop=True)
            for i, row in r.iterrows():
                ax.errorbar(row.IRR, ys, xerr=[[row.IRR - row.lo], [row.hi - row.IRR]], fmt="o",
                            color=plt.cm.tab10(i), ms=4, capsize=2, label=row.spec if ys < 7 else None)
                ys += 1
            ylab.append((ys - len(r) / 2 - .5, label))
            ys += 1
        ax.axvline(1, color="grey", lw=.8)
        ax.set_xscale("log"); ax.set_title(f"IRR {title}")
        ax.set_yticks([y for y, _ in ylab]); ax.set_yticklabels([l for _, l in ylab]); ax.invert_yaxis()
    axes[1].legend(fontsize=7, loc="lower right")
    fig.tight_layout(); fig.savefig(os.path.join(figs, "density_spec_curves.png"), dpi=130); plt.close(fig)

    g = gpd.read_file(os.path.join(a.out, "tracts.gpkg")).set_index("geoid").loc[p.index].join(
        p[["csr72", "t72", "spaces", "pop"]])
    g["req"] = g.csr72 / g.spaces / ny * 1000
    g["tix"] = g.t72 / g.spaces / ny * 1000
    g["conv"] = (g.t72 / g.csr72.replace(0, np.nan)) * 100
    fig, ax = plt.subplots(1, 3, figsize=(16, 7))
    for axi, (col, title) in zip(ax, [("req", "72-hour requests per 1,000 curb spaces / yr"),
                                      ("tix", "72-hour tickets per 1,000 curb spaces / yr"),
                                      ("conv", "Tickets per 100 requests")]):
        g.plot(column=col, ax=axi, cmap="magma_r", legend=True, linewidth=.1, edgecolor="white",
               vmin=g[col].quantile(.02), vmax=g[col].quantile(.98), missing_kwds={"color": "lightgrey"})
        axi.set_title(title); axi.set_axis_off()
    fig.tight_layout(); fig.savefig(os.path.join(figs, "72hr_maps.png"), dpi=130); plt.close(fig)

    yr = pd.DataFrame({"72-hour requests": csr[csr.kind == "72hr"].groupby("year").size(),
                       "72-hour tickets": df[df.cat == "72hr"].groupby("year").size()}).loc[2020:2025]
    ax = yr.plot(marker="o", figsize=(8, 4), logy=True)
    ax.set_ylabel("per year (log)"); plt.tight_layout(); plt.savefig(os.path.join(figs, "72hr_by_year.png"), dpi=130); plt.close()

    p.drop(columns=["q_poc", "q_inc"]).to_csv(os.path.join(a.out, "tract_panel_72hr.csv"))
    open(os.path.join(a.out, "results_72hr_density.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
