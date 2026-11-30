"""Enforcement against neighbourhood composition for each Washington protected class that can be measured
at tract level (see analysis/protected_classes.md for which classes, which laws, and why others are left out).

    python analysis/protected_classes.py --out C:\\SMCData\\analysis

Needs tract_panel_72hr.csv (complaints_density.py) and tracts.csv (build_tracts.py, with the protected-class
and decennial columns). Writes results_protected_classes.md and figures/protected_classes.png.

For each measure and outcome: negative binomial, exposure offset, density splines + curb mix, errors
clustered by Community Reporting Area. Effects are per one standard deviation across Seattle tracts, so
classes with different ranges are comparable. Spec A leaves income out (income is not a protected class, and
a disparity that runs through income is still a disparity in impact); spec B adds it. p-values are adjusted
for the number of tests (Benjamini-Hochberg, within each spec).
"""
import argparse, os, sys, warnings
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from statsmodels.stats.multitest import multipletests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from complaints_density import nb, splines, irr  # noqa: E402

warnings.filterwarnings("ignore")

# measure column -> (class, label, source, reliability note)
MEASURES = {
    "dec_pct_poc":      ("race / color / ethnicity", "People of colour (all)", "2020 Census", "full count"),
    "dec_pct_black":    ("race / color", "Black", "2020 Census", "full count"),
    "dec_pct_hispanic": ("ethnicity", "Hispanic / Latino", "2020 Census", "full count"),
    "dec_pct_asian":    ("race / color", "Asian", "2020 Census", "full count"),
    "dec_pct_aian":     ("race / color", "American Indian / Alaska Native", "2020 Census", "full count; very small shares"),
    "dec_pct_nhpi":     ("race / color", "Native Hawaiian / Pacific Islander", "2020 Census", "full count; very small shares"),
    "dec_pct_multi":    ("race / color", "Two or more races", "2020 Census", "full count"),
    "pct_foreign_born": ("national origin", "Foreign-born", "ACS 2020-24", "ACS"),
    "pct_lep_hh":       ("national origin (proxy)", "Limited-English households", "ACS 2020-24", "ACS"),
    "pct_noncitizen":   ("citizenship / immigration status (proxy)", "Non-citizens", "ACS 2020-24", "ACS"),
    "pct_disability":   ("disability", "People with a disability", "ACS 2020-24", "ACS; narrower than the WLAD definition"),
    "pct_veteran":      ("veteran / military status", "Veterans (adults)", "ACS 2020-24", "ACS"),
}
OUTCOMES = [("All tickets", "total", "spaces"), ("Expired tabs", "tabs", "spaces"),
            ("72-hour", "t72", "spaces"), ("72-hour per complaint", "t72", "csr72"),
            ("Safety", "safety", "spaces"), ("Posted signs", "posted_signs", "spaces"),
            ("Paid parking", "paid", "paid_spaces"), ("RPZ", "rpz", "rpz_spaces")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    p = pd.read_csv(os.path.join(a.out, "tract_panel_72hr.csv"), dtype={"geoid": str}).set_index("geoid")
    tr = pd.read_csv(os.path.join(a.out, "tracts.csv"), dtype={"geoid": str}).set_index("geoid")
    newcols = [c for c in tr.columns if c not in p.columns]
    p = p.join(tr[newcols])
    p["cra"] = p.cra.astype("category")

    # reliability of each measure across Seattle tracts
    rel = []
    for m, (cls, label, src, note) in MEASURES.items():
        cv = p.get(m.replace("dec_", "") + "_cv") if not m.startswith("dec_") else None
        rel.append((cls, label, src, p[m].mean(), p[m].min(), p[m].max(), p[m].std(),
                    np.nan if cv is None else cv.median(), np.nan if cv is None else (cv > .3).mean(), note))
    rel = pd.DataFrame(rel, columns=["class", "measure", "source", "mean", "min", "max", "sd",
                                     "median_cv", "tracts_cv_over_30pct", "note"])

    rows = []
    for spec, extra in [("A: density + curb mix", []), ("B: + income", ["log_income"])]:
        for m in MEASURES:
            z = (p[m] - p[m].mean()) / p[m].std()
            for label, y, e in OUTCOMES:
                s = p[(p[e] > 0)].assign(z=z).dropna(subset=["z", "log_income"])
                X = pd.concat([s[["z"] + extra], splines(s, ["log_pop_density", "log_jobs_density"]),
                               s[["paid_share", "rpz_share"]].drop(columns=[c for c in ["paid_share", "rpz_share"]
                                                                            if (y == "paid" and c == "paid_share") or
                                                                            (y == "rpz" and c == "rpz_share")])], axis=1)
                try:
                    r = irr(nb(s[y], X, s[e], s.cra.cat.codes), ["z"])["z"]
                except Exception as ex:
                    r = (np.nan,) * 4
                rows.append((spec, m, label, len(s), *r))
    res = pd.DataFrame(rows, columns=["spec", "measure", "outcome", "tracts", "IRR", "lo", "hi", "p"])
    res["q"] = np.nan
    for spec, g in res.groupby("spec"):
        ok = g.p.notna()
        res.loc[g.index[ok], "q"] = multipletests(g.p[ok], method="fdr_bh")[1]

    # joint race model: each group's share against white (the omitted share), for the main outcomes
    joint = []
    groups = ["dec_pct_black", "dec_pct_hispanic", "dec_pct_asian", "dec_pct_multi"]
    p["dec_pct_aian_nhpi"] = p.dec_pct_aian + p.dec_pct_nhpi
    groups.append("dec_pct_aian_nhpi")
    for label, y, e in OUTCOMES[:5]:
        s = p[p[e] > 0].copy()
        X = pd.concat([(s[groups] - s[groups].mean()) / s[groups].std(), splines(s, ["log_pop_density", "log_jobs_density"]),
                       s[["paid_share", "rpz_share"]]], axis=1)
        try:
            out = irr(nb(s[y], X, s[e], s.cra.cat.codes), groups)
            for gname, v in out.items():
                joint.append((label, gname, *v))
        except Exception as ex:
            joint.append((label, "error", np.nan, np.nan, np.nan, np.nan))
    joint = pd.DataFrame(joint, columns=["outcome", "group (per 1 SD, vs white)", "IRR", "lo", "hi", "p"])

    # ---- write-up
    def cell(r):
        star = "**" if r.q < .05 else ""
        return f"{star}{r.IRR:.2f}{star} ({r.lo:.2f}–{r.hi:.2f})"
    md = ["# Enforcement and Washington protected classes (tract level)", "",
          "Ecological: each measure is the share of a tract's residents in a class, and tickets are counted where "
          "the car was parked. Nothing here says who received a ticket. See `protected_classes.md` for the legal "
          "frame and the classes that can't be measured.", "",
          "## Measures and their reliability", "",
          "Coefficient of variation (CV) from ACS margins of error; above 30% is the usual 'use with caution' line. "
          "Race and ethnicity use 2020 Census full counts for that reason.", "",
          rel.round(3).to_markdown(index=False), ""]
    for spec in res.spec.unique():
        t = res[res.spec == spec].copy()
        t["cell"] = t.apply(cell, axis=1)
        w = t.pivot(index="measure", columns="outcome", values="cell").reindex(
            index=list(MEASURES), columns=[o[0] for o in OUTCOMES])
        w.index = [MEASURES[m][1] for m in w.index]
        md += [f"## Spec {spec}", "",
               "IRR per 1 SD higher share (95% CI). **Bold** = significant after adjusting for the number of tests "
               "(Benjamini-Hochberg q < 0.05).", "", w.to_markdown(), ""]
    md += ["## Race groups together (spec A, per 1 SD of each share, white share omitted)", "",
           "Group shares are strongly correlated across tracts (and with foreign-born share), so this model asks a "
           "lot of 176 tracts; read it as a check on which group drives a pooled effect, not as separate estimates.", "",
           joint.round(3).to_markdown(index=False), ""]
    open(os.path.join(a.out, "results_protected_classes.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    res.to_csv(os.path.join(a.out, "protected_classes_models.csv"), index=False)

    # ---- figure: forest plot, spec A, three key outcomes
    fig, axes = plt.subplots(1, 3, figsize=(17, 6), sharey=True)
    for ax, outcome in zip(axes, ["All tickets", "72-hour", "72-hour per complaint"]):
        for j, spec in enumerate(res.spec.unique()):
            t = res[(res.spec == spec) & (res.outcome == outcome)].set_index("measure").reindex(list(MEASURES))
            y = np.arange(len(t)) + (j - .5) * .3
            ax.errorbar(t.IRR, y, xerr=[t.IRR - t.lo, t.hi - t.IRR], fmt="o", ms=4, capsize=2,
                        color=plt.cm.tab10(j), label=spec)
        ax.axvline(1, color="grey", lw=.8); ax.set_xscale("log"); ax.set_title(f"{outcome} (IRR per 1 SD)")
        ax.set_yticks(range(len(MEASURES))); ax.set_yticklabels([MEASURES[m][1] for m in MEASURES])
    axes[0].invert_yaxis(); axes[-1].legend(fontsize=8)
    fig.tight_layout(); fig.savefig(os.path.join(a.out, "figures", "protected_classes.png"), dpi=130); plt.close(fig)
    print("\n".join(md))


if __name__ == "__main__":
    main()
