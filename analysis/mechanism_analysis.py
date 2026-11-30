"""Disparate-enforcement models by enforcement mechanism (see analysis/ticket_types.md).

    python analysis/mechanism_analysis.py --out C:\\SMCData\\analysis

Analytic sample: tickets_mech.parquet with core == True (Seattle tracts, SPD, printed, 2021-2025, passenger
vehicles and vans; no RVs, trailers or commercial vehicles; no special types).

Designs, per group:
  D1 rate per exposure        tickets / type-specific curb exposure (paid, RPZ or time-limited spaces; all
                              curb spaces otherwise). For regulated curb this measures enforcement effort.
  D2 rate given presence      tickets / officer-hours present in the tract, measured from the officer's OTHER
                              ticket types (leave-own-group-out); log curb spaces as a covariate. Asks: once an
                              officer is there, are more of these tickets written in some neighbourhoods?
  D3 within officer           officer x tract counts, officer fixed effects, exposure = that officer's hours in
                              that tract from other ticket types. Same officer, different neighbourhoods.
  C  per complaint            complaint-driven groups: tickets / resident service requests (2022-2025).
Each design is run without income (A) and with income (B). Negative binomial (D1, D2, C) or Poisson with
fixed effects (D3); density splines and curb mix throughout; errors clustered by Community Reporting Area;
Benjamini-Hochberg adjustment across all tests within A and within B.
Writes results_mechanism.md, mechanism_models.csv, figures/mechanism_*.png.
"""
import argparse, os, sys, warnings
import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from complaints_density import nb, splines, irr  # noqa: E402

warnings.filterwarnings("ignore")

MEASURES = {"dec_pct_poc": "People of colour", "dec_pct_black": "Black", "dec_pct_hispanic": "Hispanic / Latino",
            "dec_pct_asian": "Asian", "dec_pct_aian": "AIAN", "dec_pct_nhpi": "NHPI",
            "pct_foreign_born": "Foreign-born", "pct_noncitizen": "Non-citizens", "pct_disability": "Disability"}
REGULATED = {"paid": "paid_spaces", "rpz": "rpz_spaces", "time_limit": "tl_spaces"}
DISCRETIONARY = ["tabs", "safety", "position"]
COMPLAINT = {"72hr": ("csr72", range(2022, 2026)), "driveway": ("csr_parking", range(2022, 2026))}
CONTEXT = ["posted_temp", "peak", "load_zone"]


def controls(s, drop=()):
    cm = [c for c in ["paid_share", "rpz_share"] if c not in drop]
    return pd.concat([splines(s, ["log_pop_density", "log_jobs_density"]), s[cm]], axis=1)


def poisson_fe(df, y, exposure, X, fe, groups):
    D = pd.get_dummies(df[fe], prefix="fe", drop_first=True, dtype=float)
    Z = sm.add_constant(pd.concat([X, D], axis=1), has_constant="add").astype(float)
    m = sm.GLM(df[y].astype(float), Z, family=sm.families.Poisson(), exposure=df[exposure]).fit(
        cov_type="cluster", cov_kwds={"groups": groups})
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    figs = os.path.join(a.out, "figures")
    t = pd.read_parquet(os.path.join(a.out, "tickets_mech.parquet"))
    p = pd.read_csv(os.path.join(a.out, "tract_panel_rv.csv"), dtype={"geoid": str}).set_index("geoid")
    p = p[(p["pop"] > 0) & (p.spaces > 0)].copy()
    p["cra"] = p.cra.astype("category")
    p["log_spaces"] = np.log(p.spaces)
    csr = pd.read_parquet(os.path.join(a.out, "csr_parking.parquet"))

    # ---- officer presence: distinct officer-hours with a ticket in the tract, from ALL SPD tickets in Seattle
    # tracts 2021-2025 (any vehicle, any type); computed per group with that group's own tickets left out
    allt = t[t.citing_agency.eq("Seattle Police Department") & t.year.between(2021, 2025) &
             t.geoid_tract.isin(p.index) & t.officer_id.ne("")].copy()
    allt["ohour"] = allt.when.dt.strftime("%Y-%m-%d %H")
    keys = allt[["officer_id", "ohour", "geoid_tract", "mech"]]
    # officer-hour-tract cells and the set of groups seen in each
    cell = keys.groupby(["officer_id", "ohour", "geoid_tract"]).mech.agg(lambda s: frozenset(s))
    pres_all = cell.groupby(level="geoid_tract").size()

    def presence_excl(g, by_officer=False):
        ok = cell[cell.map(lambda s: bool(s - {g}))]
        lv = ["officer_id", "geoid_tract"] if by_officer else "geoid_tract"
        return ok.groupby(level=lv).size()

    core = t[t.core]
    rows, notes = [], []

    def record(design, group, measure, spec, n, r):
        rows.append({"design": design, "group": group, "measure": measure, "spec": spec, "n": n,
                     "IRR": r[0], "lo": r[1], "hi": r[2], "p": r[3]})

    def z(s, m):
        return (s[m] - p[m].mean()) / p[m].std()

    for spec, inc in (("A", []), ("B", ["log_income"])):
        # D1 regulated: effort per regulated space
        for g, e in REGULATED.items():
            y = core[core.mech.eq(g)].groupby("geoid_tract").size().reindex(p.index, fill_value=0)
            s = p.assign(y=y)[p[e] > 0].dropna(subset=["log_income"])
            drop = ("paid_share",) if g == "paid" else ("rpz_share",) if g == "rpz" else ()
            for m in MEASURES:
                X = pd.concat([z(s, m).rename("z"), s[inc], controls(s, drop)], axis=1)
                try:
                    record("D1 per exposure", g, m, spec, len(s), irr(nb(s.y, X, s[e], s.cra.cat.codes), ["z"])["z"])
                except Exception as ex:
                    notes.append(f"D1 {g} {m} {spec}: {ex}")
        # discretionary groups: D1, D2, D3
        for g in DISCRETIONARY:
            y = core[core.mech.eq(g)].groupby("geoid_tract").size().reindex(p.index, fill_value=0)
            pres = presence_excl(g).reindex(p.index, fill_value=0)
            s = p.assign(y=y, pres=pres).dropna(subset=["log_income"])
            s2 = s[s.pres > 0]
            # D3 panel: officer x tract
            yo = core[core.mech.eq(g)].groupby(["officer_id", "geoid_tract"]).size()
            po = presence_excl(g, by_officer=True)
            op = pd.DataFrame({"pres": po}).join(yo.rename("y")).fillna({"y": 0}).reset_index()
            op = op[op.geoid_tract.isin(s.index)]
            # keep officers with real time in several tracts
            busy = op.groupby("officer_id").pres.sum()
            op = op[op.officer_id.isin(busy[busy >= 200].index)]
            op = op.join(s, on="geoid_tract", rsuffix="_t")
            for m in MEASURES:
                try:
                    X = pd.concat([z(s, m).rename("z"), s[inc], controls(s)], axis=1)
                    record("D1 per exposure", g, m, spec, len(s), irr(nb(s.y, X, s.spaces, s.cra.cat.codes), ["z"])["z"])
                except Exception as ex:
                    notes.append(f"D1 {g} {m} {spec}: {ex}")
                try:
                    X = pd.concat([z(s2, m).rename("z"), s2[inc + ["log_spaces"]], controls(s2)], axis=1)
                    record("D2 given presence", g, m, spec, len(s2), irr(nb(s2.y, X, s2.pres, s2.cra.cat.codes), ["z"])["z"])
                except Exception as ex:
                    notes.append(f"D2 {g} {m} {spec}: {ex}")
                try:
                    Xo = pd.concat([((op[m] - p[m].mean()) / p[m].std()).rename("z"), op[inc + ["log_spaces"]],
                                    splines(op, ["log_pop_density", "log_jobs_density"]), op[["paid_share", "rpz_share"]]], axis=1)
                    mo = poisson_fe(op, "y", "pres", Xo, "officer_id", op.cra.cat.codes.values)
                    record("D3 within officer", g, m, spec, len(op), irr(mo, ["z"])["z"])
                except Exception as ex:
                    notes.append(f"D3 {g} {m} {spec}: {ex}")
        # deployment: officer-hours present per curb space (all ticket types), and the part of presence not
        # tied to regulated curb (officer-hours whose tickets are all outside paid/RPZ/time-limited groups)
        reg_free = cell[cell.map(lambda s: not (s & set(REGULATED)))].groupby(level="geoid_tract").size()
        for g, pr in (("all presence", pres_all), ("presence away from regulated curb", reg_free)):
            s = p.assign(pres=pr.reindex(p.index, fill_value=0)).dropna(subset=["log_income"])
            for m in MEASURES:
                X = pd.concat([z(s, m).rename("z"), s[inc], controls(s)], axis=1)
                try:
                    record("Deployment", g, m, spec, len(s), irr(nb(s.pres, X, s.spaces, s.cra.cat.codes), ["z"])["z"])
                except Exception as ex:
                    notes.append(f"Deployment {g} {m} {spec}: {ex}")
        # complaint-driven: per resident request (passenger vehicles and vans only)
        for g, (e, yrs) in COMPLAINT.items():
            kind = "72hr" if e == "csr72" else "parking"
            req = csr[(csr.kind == kind) & csr.year.isin(yrs)].groupby("geoid").size().reindex(p.index, fill_value=0)
            y = core[core.mech.eq(g) & core.year.isin(yrs)].groupby("geoid_tract").size().reindex(p.index, fill_value=0)
            s = p.assign(y=y, req=req)
            s = s[s.req > 0].dropna(subset=["log_income"])
            for m in MEASURES:
                X = pd.concat([z(s, m).rename("z"), s[inc], controls(s)], axis=1)
                try:
                    record("C per complaint", g, m, spec, len(s), irr(nb(s.y, X, s.req, s.cra.cat.codes), ["z"])["z"])
                except Exception as ex:
                    notes.append(f"C {g} {m} {spec}: {ex}")
                Xr = pd.concat([z(s, m).rename("z"), s[inc], controls(s)], axis=1)
                try:   # are complaints themselves higher? (requests per curb space)
                    record("C complaints filed", g, m, spec, len(s), irr(nb(s.req, Xr, s.spaces, s.cra.cat.codes), ["z"])["z"])
                except Exception as ex:
                    notes.append(f"C-req {g} {m} {spec}: {ex}")

    res = pd.DataFrame(rows)
    res["q"] = np.nan
    for spec, g in res.groupby("spec"):
        res.loc[g.index, "q"] = multipletests(g.p, method="fdr_bh")[1]
    res.to_csv(os.path.join(a.out, "mechanism_models.csv"), index=False)

    # ---- descriptive: context groups and the sample
    steps = pd.read_csv(os.path.join(a.out, "sample_steps.csv"))
    types = pd.read_csv(os.path.join(a.out, "ticket_types.csv"))
    ctx = []
    p["q_poc"] = pd.qcut(p.dec_pct_poc, 5, labels=["Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    yrs = 5
    for g in list(REGULATED) + DISCRETIONARY + CONTEXT + list(COMPLAINT):
        y = core[core.mech.eq(g)].groupby("geoid_tract").size().reindex(p.index, fill_value=0)
        e = REGULATED.get(g, "spaces")
        gg = p.assign(y=y).groupby("q_poc", observed=True)
        ctx.append((g, *(gg.y.sum() / gg[e].sum().replace(0, np.nan) / yrs * 1000).round(1).tolist()))
    ctx = pd.DataFrame(ctx, columns=["group", "Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    pres_q = p.assign(pr=pres_all.reindex(p.index, fill_value=0)).groupby("q_poc", observed=True)
    pres_line = (pres_q.pr.sum() / pres_q.spaces.sum() / yrs * 1000).round(1).tolist()

    def cell_txt(r):
        b = "**" if r.q < .05 else ""
        return f"{b}{r.IRR:.2f}{b} ({r.lo:.2f}–{r.hi:.2f})"

    md = ["# Disparate enforcement by mechanism", "",
          "Built on the taxonomy in `ticket_types.md`. Effects are incidence-rate ratios per 1 SD higher share of "
          "residents in the class (across Seattle tracts). **Bold** = Benjamini–Hochberg q < 0.05 across all tests "
          "in the same spec. A = without income, B = with income.", "",
          "## Analytic sample", "", steps.to_markdown(index=False), "",
          "## Tickets per 1,000 curb spaces per year, by tract quintile of residents of colour", "",
          "Exposure is the type's own curb (paid, RPZ, time-limited spaces) for regulated groups and all curb spaces "
          "otherwise.", "", ctx.to_markdown(index=False), "",
          f"Officer presence (officer-hours with any ticket, per 1,000 curb spaces per year) by the same quintiles: "
          f"{', '.join(map(str, pres_line))}.", ""]
    order = [("Regulated curb: enforcement effort", "D1 per exposure", list(REGULATED)),
             ("Deployment: officer-hours present per curb space", "Deployment",
              ["all presence", "presence away from regulated curb"]),
             ("Discretionary: rate per curb space", "D1 per exposure", DISCRETIONARY),
             ("Discretionary: given officer presence", "D2 given presence", DISCRETIONARY),
             ("Discretionary: within officer", "D3 within officer", DISCRETIONARY),
             ("Complaint-driven: tickets per resident request", "C per complaint", list(COMPLAINT)),
             ("Complaint-driven: requests filed per curb space", "C complaints filed", list(COMPLAINT))]
    for spec in ("A", "B"):
        md += [f"## Spec {spec} ({'without' if spec == 'A' else 'with'} income)", ""]
        for title, design, groups in order:
            r = res[(res.spec == spec) & (res.design == design) & res.group.isin(groups)].copy()
            if r.empty:
                continue
            r["cell"] = r.apply(cell_txt, axis=1)
            w = r.pivot(index="measure", columns="group", values="cell").reindex(index=list(MEASURES), columns=groups)
            w.index = [MEASURES[m] for m in w.index]
            n = r.groupby("group").n.first().reindex(groups)
            md += [f"### {title}", "", f"n = {', '.join(f'{g}: {int(v):,}' for g, v in n.items())} "
                   f"({'officer x tract cells' if design.startswith('D3') else 'tracts'})", "", w.to_markdown(), ""]
    if notes:
        md += ["## Fits that failed", ""] + [f"- {x}" for x in notes] + [""]
    open(os.path.join(a.out, "results_mechanism.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")

    # ---- figure: people of colour, foreign-born, disability across designs and groups (spec A and B)
    show = ["dec_pct_poc", "pct_foreign_born", "pct_disability"]
    panels = [("D1 per exposure", g) for g in REGULATED] + [(d, g) for g in DISCRETIONARY for d in
              ("D1 per exposure", "D2 given presence", "D3 within officer")] + [("C per complaint", g) for g in COMPLAINT]
    fig, axes = plt.subplots(1, len(show), figsize=(18, 8), sharey=True)
    for ax, m in zip(axes, show):
        for j, spec in enumerate(("A", "B")):
            r = res[(res.measure == m) & (res.spec == spec)].set_index(["design", "group"]).reindex(panels)
            yy = np.arange(len(panels)) + (j - .5) * .3
            ax.errorbar(r.IRR, yy, xerr=[r.IRR - r.lo, r.hi - r.IRR], fmt="o", ms=4, capsize=2,
                        color=plt.cm.tab10(j), label=f"spec {spec}")
        ax.axvline(1, color="grey", lw=.8); ax.set_xscale("log"); ax.set_title(f"{MEASURES[m]} (IRR per 1 SD)")
        ax.set_yticks(range(len(panels))); ax.set_yticklabels([f"{g}: {d}" for d, g in panels], fontsize=8)
    axes[0].invert_yaxis(); axes[-1].legend()
    fig.tight_layout(); fig.savefig(os.path.join(figs, "mechanism_forest.png"), dpi=130); plt.close(fig)
    print("\n".join(md))


if __name__ == "__main__":
    main()
