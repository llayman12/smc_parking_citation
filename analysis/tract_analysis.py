"""First-pass analysis: does parking enforcement intensity differ across Seattle census tracts by race and
income, once curb parking supply and activity are accounted for?

    python analysis/tract_analysis.py --csv C:\\SMCData\\parking_citations.csv --out C:\\SMCData\\analysis

Needs tracts.csv / tracts.gpkg (build_tracts.py) and curb_by_tract.csv (fetch_curb.py) in --out.
Writes tract_panel.csv (one row per tract with counts by category), results.md and figures/*.png.

Unit of analysis: the tract where the ticket was written (from the OCR'd infraction location). Tract
demographics describe where the car was parked, not who owns it; read results as "enforcement in
neighbourhoods like X", not "enforcement of people like X".
"""
import argparse, os, re
import numpy as np
import pandas as pd
import geopandas as gpd
import statsmodels.api as sm
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

YEARS = range(2021, 2026)   # full years after the 2020 enforcement pause

# violation text (OCR'd, first match wins) -> analysis category
CATEGORIES = [
    ("paid",         r"PAYMENT|PAY STATION|^PKG VIOLATIONS"),
    ("tabs",         r"IMPROPER LICENSE|LICENSE DISPLAY"),
    ("rpz",          r"RESTRICTED PARKING ZONE|RPZ|EVENT RESTRICTED"),
    ("72hr",         r"SEVENTY|72"),
    ("time_limit",   r"OVERTIME"),
    ("peak",         r"PEAK"),
    ("posted_signs", r"PROHIBITED AREA|TOW AWAY"),
    ("safety",       r"HYDRANT|STOP SIGN|CROSSWALK|DRIVEWAY|ALLEY|CURB RAMP|SIDEWALK|PLANTING|BLOCKING|"
                     r"BUS ZONE|DOUBLE PARK|CURB BULB|CLEAR ROADWAY|TRAIL|BIKE"),
    ("load_zone",    r"LOAD|CLASS OF VEHICLE|FOOD VEHICLE|SHUTTLE|CAR SHAR|CARPOOL|TYPE OF VEHICLE|TAXI"),
]
# SMC section -> category, for tickets whose violation text didn't OCR
CODE_CAT = {"11.76.015": "paid", "11.76.001": "paid", "11.72.145": "tabs", "11.72.351": "rpz",
            "11.72.440": "72hr", "11.72.260": "time_limit", "11.72.268": "time_limit", "11.72.300": "peak",
            "11.72.330": "posted_signs", "11.72.160": "safety", "11.72.168": "safety", "11.72.370": "safety",
            "11.72.110": "safety", "11.72.075": "load_zone", "11.72.285": "load_zone", "11.72.215": "load_zone"}
CATS = [c for c, _ in CATEGORIES] + ["other"]

# which curb measure is the exposure for each category (spaces where that violation can happen)
EXPOSURE = {"paid": "paid_spaces", "rpz": "rpz_spaces", "time_limit": "tl_spaces",
            "72hr": "spaces", "tabs": "spaces", "safety": "spaces", "posted_signs": "spaces",
            "peak": "spaces", "load_zone": "spaces", "other": "spaces", "total": "spaces"}


def categorise(df):
    v = df.violation.str.replace(r"^[\d\.A-Z]*\s*\|\s*", "", regex=True).str.upper()
    code = df.smc.str.extract(r"(11\.\d\d\.\d{3})")[0]
    cat = pd.Series(pd.NA, index=df.index, dtype="object")
    for name, pat in CATEGORIES:
        hit = cat.isna() & v.str.contains(pat, regex=True)
        cat[hit] = name
    cat = cat.fillna(code.map(CODE_CAT)).fillna("other")
    return cat


def load(csv_or_parquet):
    cols = ["citation_number", "violation_date", "violation", "smc", "fine", "public_comments",
            "geoid_tract", "plate_state", "officer_id"]
    if csv_or_parquet.endswith(".parquet"):
        df = pd.read_parquet(csv_or_parquet, columns=cols)
    else:
        df = pd.read_csv(csv_or_parquet, dtype=str, keep_default_na=False, usecols=cols)
    t = pd.to_datetime(df.violation_date, utc=True, errors="coerce").dt.tz_convert("America/Los_Angeles")
    df["year"] = t.dt.year
    df["cat"] = categorise(df)
    df["complaint"] = df.public_comments.str.upper().str.contains(r"COMPLAINT|CSR\b", regex=True)
    df["fine"] = pd.to_numeric(df.fine, errors="coerce")
    return df


def nb_irr(y, X, exposure):
    """Negative binomial (NB2) with log exposure offset; returns IRRs with robust 95% CIs."""
    X = sm.add_constant(X)
    m = sm.NegativeBinomial(y, X, exposure=exposure).fit(disp=0, maxiter=500, cov_type="HC1")
    ci = np.exp(m.conf_int())
    out = pd.DataFrame({"IRR": np.exp(m.params), "lo": ci[0], "hi": ci[1], "p": m.pvalues})
    return out.drop(index=["const", "alpha"], errors="ignore"), m


def fmt_irr(t):
    return "\n".join(f"| {k} | {r.IRR:.2f} | {r.lo:.2f}–{r.hi:.2f} | {r.p:.3g} |" for k, r in t.iterrows())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=r"C:\SMCData\parking_citations.csv")
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    figs = os.path.join(a.out, "figures")
    os.makedirs(figs, exist_ok=True)

    df = load(a.csv)
    tr = pd.read_csv(os.path.join(a.out, "tracts.csv"), dtype={"geoid": str}).set_index("geoid")
    curb = pd.read_csv(os.path.join(a.out, "curb_by_tract.csv"), dtype={"geoid": str}).set_index("geoid")
    seattle = tr[tr.in_seattle].index

    n_all = len(df)
    d = df[df.year.isin(YEARS)]
    n_years = len(d)
    d_geo = d[d.geoid_tract != ""]
    d_sea = d_geo[d_geo.geoid_tract.isin(seattle)]
    log = [f"- Tickets OCR'd (all years): {n_all:,}",
           f"- {YEARS.start}–{YEARS.stop - 1}: {n_years:,}; with a tract {len(d_geo):,} "
           f"({len(d_geo) / n_years:.1%}); in a Seattle tract {len(d_sea):,}"]

    # tract panel: counts per category (all years pooled, annualised later)
    counts = d_sea.pivot_table(index="geoid_tract", columns="cat", values="citation_number", aggfunc="count",
                               fill_value=0).reindex(columns=CATS, fill_value=0)
    counts["total"] = counts[CATS].sum(axis=1)
    counts["complaint"] = d_sea[d_sea.complaint].groupby("geoid_tract").size()
    counts["72hr_complaint"] = d_sea[d_sea.complaint & (d_sea.cat == "72hr")].groupby("geoid_tract").size()
    counts["out_of_state"] = d_sea[~d_sea.plate_state.isin(["WA", ""])].groupby("geoid_tract").size()
    counts["fine_sum"] = d_sea.groupby("geoid_tract").fine.sum()
    counts = counts.fillna(0)
    panel = tr.loc[seattle].join(curb).join(counts).fillna({c: 0 for c in counts.columns})
    panel.index.name = "geoid"
    panel.to_csv(os.path.join(a.out, "tract_panel.csv"))

    in_paid = panel.loc[panel.paid_spaces > 0, "paid"].sum() / panel.paid.sum()
    log.append(f"- Location check: {in_paid:.1%} of paid-parking tickets fall in tracts that SDOT lists as "
               "having paid curb spaces")
    ny = len(YEARS)
    p = panel[(panel["pop"] > 0) & (panel.spaces > 0)].copy()
    log.append(f"- Seattle tracts analysed: {len(p)} of {len(panel)} (pop > 0 and curb spaces > 0)")

    # ---- descriptive: tickets per 1,000 curb spaces per year by demographic quintile
    p["q_poc"] = pd.qcut(p.pct_poc, 5, labels=["Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    p["q_inc"] = pd.qcut(p.med_hh_income.rank(method="first"), 5,
                         labels=["Q1 (lowest income)", "Q2", "Q3", "Q4", "Q5 (highest)"])
    desc = []
    for q in ["q_poc", "q_inc"]:
        g = p.groupby(q, observed=True)
        t = pd.DataFrame({"tracts": g.size(), "residents": g["pop"].sum(), "curb_spaces": g.spaces.sum()})
        for c in ["total", "paid", "tabs", "rpz", "72hr", "safety", "posted_signs"]:
            exp = EXPOSURE[c]
            t[f"{c}_per_1k_{'sp' if exp == 'spaces' else exp.split('_')[0]}"] = \
                g[c].sum() / ny / g[exp].sum().replace(0, np.nan) * 1000
        t["tabs_share"] = g.tabs.sum() / g.total.sum()
        t["72hr_share"] = g["72hr"].sum() / g.total.sum()
        t["complaint_share"] = g.complaint.sum() / g.total.sum()
        desc.append(t)

    # ---- models: NB with exposure offset; demographics alone, then with activity/supply controls
    p["poc_10pp"] = p.pct_poc * 10
    p["log_income"] = np.log(p.med_hh_income)
    p["log_jobs_density"] = np.log1p(p.job_density)
    p["log_pop_density"] = np.log1p(p.pop_density)
    p["paid_share"] = p.paid_spaces / p.spaces
    p["rpz_share"] = p.rpz_spaces / p.spaces
    p["renter_10pp"] = p.pct_renter * 10
    demo = ["poc_10pp", "log_income"]
    ctrl = ["log_jobs_density", "log_pop_density", "paid_share", "rpz_share", "renter_10pp"]
    pm = p.dropna(subset=demo + ctrl)
    models = []
    for c in ["total", "tabs", "72hr", "safety", "posted_signs", "paid", "rpz"]:
        exp = EXPOSURE[c]
        s = pm[pm[exp] > 0]
        for label, X in [("demographics", demo), ("+ controls", demo + ctrl)]:
            xs = [x for x in X if not (c == "paid" and x == "paid_share") and not (c == "rpz" and x == "rpz_share")]
            try:
                t, m = nb_irr(s[c], s[xs], s[exp])
                models.append((c, label, len(s), t))
            except Exception as e:
                models.append((c, label, len(s), str(e)))

    # ---- ticket mix: share of a tract's tickets that are tabs / 72-hour (binomial GLM, robust SEs)
    mix = []
    for c in ["tabs", "72hr"]:
        s = pm[pm.total >= 50]
        X = sm.add_constant(s[demo + ctrl])
        m = sm.GLM(np.column_stack([s[c], s.total - s[c]]), X, family=sm.families.Binomial()).fit(cov_type="HC1")
        ci = np.exp(m.conf_int())
        mix.append((c, len(s), pd.DataFrame({"IRR": np.exp(m.params), "lo": ci[0], "hi": ci[1], "p": m.pvalues})
                    .drop(index="const")))

    # ---- figures
    g = gpd.read_file(os.path.join(a.out, "tracts.gpkg")).set_index("geoid").loc[p.index]
    g = g.join(p[["total", "spaces", "pct_poc", "med_hh_income", "tabs"]])
    g["rate"] = g.total / ny / g.spaces * 1000
    g["tabs_rate"] = g.tabs / ny / g.spaces * 1000
    fig, ax = plt.subplots(1, 4, figsize=(20, 7))
    for axi, (col, title, cmap, log_) in zip(ax, [("rate", "Tickets per 1,000 curb spaces / yr", "magma_r", True),
                                                   ("tabs_rate", "Expired-tab tickets per 1,000 spaces / yr", "magma_r", True),
                                                   ("pct_poc", "Share people of colour (ACS)", "viridis", False),
                                                   ("med_hh_income", "Median household income (ACS)", "viridis", False)]):
        from matplotlib.colors import LogNorm
        scale = ({"norm": LogNorm(vmin=max(g[col].quantile(.02), 1e-3), vmax=g[col].quantile(.98))} if log_
                 else {"vmin": g[col].min(), "vmax": g[col].max()})
        g.plot(column=col, ax=axi, cmap=cmap, legend=True, linewidth=0.1, edgecolor="white",
               missing_kwds={"color": "lightgrey"}, **scale)
        axi.set_title(title); axi.set_axis_off()
    fig.tight_layout(); fig.savefig(os.path.join(figs, "maps.png"), dpi=130); plt.close(fig)

    fig, ax = plt.subplots(1, 3, figsize=(16, 4.8))
    for axi, c in zip(ax, ["total", "tabs", "72hr"]):
        r = p[c] / ny / p.spaces * 1000
        axi.scatter(p.pct_poc, r, s=np.sqrt(p["pop"]) / 2, alpha=.6)
        axi.set_yscale("log"); axi.set_xlabel("Share people of colour"); axi.set_ylabel("per 1,000 curb spaces / yr")
        axi.set_title({"total": "All tickets", "tabs": "Improper license display (tabs)", "72hr": "72-hour rule"}[c])
    fig.tight_layout(); fig.savefig(os.path.join(figs, "scatter_poc.png"), dpi=130); plt.close(fig)

    yr = d_sea.pivot_table(index="year", columns="cat", values="citation_number", aggfunc="count")
    ax = yr[CATS].plot.bar(stacked=True, figsize=(10, 5), colormap="tab10")
    ax.set_ylabel("tickets (Seattle tracts)"); ax.legend(ncol=2, fontsize=8)
    plt.tight_layout(); plt.savefig(os.path.join(figs, "by_year.png"), dpi=130); plt.close()

    # ---- write-up
    md = ["# Parking enforcement by Seattle census tract: first pass", "", "## Data", *log, "",
          "Category counts (Seattle tracts, pooled):", "",
          "| category | tickets | share |", "|---|---|---|"]
    tot = counts[CATS].sum()
    md += [f"| {c} | {tot[c]:,.0f} | {tot[c] / tot.sum():.1%} |" for c in CATS]
    for t, name in zip(desc, ["share people of colour", "median household income"]):
        md += ["", f"## Rates by tract quintile of {name}", "", t.round(3).to_markdown()]
    md += ["", "## Negative binomial models (incidence-rate ratios)", "",
           "Outcome: tickets in the tract, 2021–2025; offset: curb spaces of the relevant type. `poc_10pp` = "
           "per 10 percentage points more residents of colour; `log_income` = per e-fold (~2.7×) median "
           "household income. Robust (HC1) 95% intervals."]
    for c, label, n, t in models:
        md += ["", f"**{c}** ({label}, {n} tracts, exposure `{EXPOSURE[c]}`)", ""]
        md += ([f"error: {t}"] if isinstance(t, str) else
               ["| term | IRR | 95% CI | p |", "|---|---|---|---|", fmt_irr(t)])
    md += ["", "## Ticket mix (odds ratios, binomial GLM)", "",
           "Share of a tract's tickets in a category; tracts with at least 50 tickets."]
    for c, n, t in mix:
        md += ["", f"**{c} share** ({n} tracts)", "", "| term | OR | 95% CI | p |", "|---|---|---|---|", fmt_irr(t)]
    open(os.path.join(a.out, "results.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
