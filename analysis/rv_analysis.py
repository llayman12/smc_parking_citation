"""Does vehicle residency explain the 72-hour gap?

Uses the body style printed on each ticket (extract_vehicle.py) to separate likely-dwelling vehicles (RVs,
campers, vans, buses, non-boat trailers) from ordinary cars, and two tract-level signals of vehicle
residency / homelessness: RVs ticketed for anything other than the 72-hour rule (RVs parked there), and
"Unauthorized Encampment" service requests.

    python analysis/rv_analysis.py --out C:\\SMCData\\analysis

Needs citations_cat.parquet (written when tract_analysis.load() output is cached; rebuilt here if missing),
vehicles.parquet, csr_parking.parquet and tract_panel_72hr.csv + tracts.csv. Writes results_rv.md and
figures/rv_*.png.
"""
import argparse, os, sys, warnings
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from complaints_density import nb, splines, irr  # noqa: E402
from tract_analysis import load  # noqa: E402

warnings.filterwarnings("ignore")
YEARS = range(2022, 2026)


def dwelling_type(v):
    style = v.veh_style.str.upper().fillna("")
    strict = v.veh_class.eq("rv")
    broad = strict | v.veh_class.eq("van") | style.str.contains(r"\bBUS\b|STEP VA") | \
        (v.veh_class.eq("trailer") & ~style.str.contains("BOAT"))
    return strict, broad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    ap.add_argument("--csv", default=r"C:\SMCData\parking_citations.csv")
    a = ap.parse_args()
    cache = os.path.join(a.out, "citations_cat.parquet")
    if not os.path.exists(cache):
        load(a.csv).to_parquet(cache)
    c = pd.read_parquet(cache, columns=["citation_number", "cat", "year", "complaint", "geoid_tract"])
    v = pd.read_parquet(os.path.join(a.out, "vehicles.parquet"))
    v["rv"], v["dwelling"] = dwelling_type(v)
    d = c.merge(v[["citation_number", "veh_class", "rv", "dwelling"]], on="citation_number", how="left")
    d[["rv", "dwelling"]] = d[["rv", "dwelling"]].fillna(False)
    d = d[d.year.isin(YEARS)]

    p = pd.read_csv(os.path.join(a.out, "tract_panel_72hr.csv"), dtype={"geoid": str}).set_index("geoid")
    tr = pd.read_csv(os.path.join(a.out, "tracts.csv"), dtype={"geoid": str}).set_index("geoid")
    p = p.join(tr[[x for x in tr.columns if x not in p.columns]])
    d = d[d.geoid_tract.isin(p.index)]
    csr = pd.read_parquet(os.path.join(a.out, "csr_parking.parquet"))
    enc = csr[(csr.kind == "encampment") & csr.year.isin(YEARS)].groupby("geoid").size()

    h = d[d.cat == "72hr"]
    cnt = lambda s: s.groupby("geoid_tract").size()
    p["t72_rv"] = cnt(h[h.rv])
    p["t72_dwelling"] = cnt(h[h.dwelling])
    p["t72_car"] = cnt(h[~h.dwelling])
    p["rv_other_tix"] = cnt(d[(d.cat != "72hr") & d.rv])     # RVs ticketed for anything else = RVs parked here
    p["encampment_req"] = enc
    for col in ["t72_rv", "t72_dwelling", "t72_car", "rv_other_tix", "encampment_req"]:
        p[col] = p[col].fillna(0)
    ny = len(YEARS)
    p["log_rv_presence"] = np.log1p(p.rv_other_tix / p.spaces / ny * 1000)
    p["log_encampment"] = np.log1p(p.encampment_req / p.spaces / ny * 1000)
    p["poc_10pp"] = p.dec_pct_poc * 10
    p["cra"] = p.cra.astype("category")

    tot = len(h)
    md = ["# Does vehicle residency explain the 72-hour gap?", "",
          f"72-hour tickets {YEARS.start}–{YEARS.stop - 1} in Seattle tracts: {tot:,}. Body style is read from the "
          "ticket's `Vehicle Style` line.", "",
          "## What gets 72-hour tickets", "",
          "| vehicle | share of 72-hour tickets | share of all other tickets | over-representation |",
          "|---|---|---|---|"]
    other = d[d.cat != "72hr"]
    for cls in ["rv", "trailer", "van", "bus_truck", "pickup", "suv", "car", "motorcycle"]:
        s72, so = (h.veh_class == cls).mean(), (other.veh_class == cls).mean()
        md.append(f"| {cls} | {s72:.1%} | {so:.1%} | {s72 / so:.1f}× |")
    md += ["", f"- Likely-dwelling vehicles (RV/camper, van, bus, non-boat trailer): **{h.dwelling.mean():.1%}** of "
           f"72-hour tickets vs {other.dwelling.mean():.1%} of other tickets.",
           f"- RVs/campers alone: {h.rv.mean():.1%} vs {other.rv.mean():.2%}.",
           f"- Complaint-marked: {h[h.dwelling].complaint.mean():.0%} of dwelling-type vs "
           f"{h[~h.dwelling].complaint.mean():.0%} of other 72-hour tickets.", ""]

    # quintiles
    p["q_poc"] = pd.qcut(p.dec_pct_poc, 5, labels=["Q1 (whitest)", "Q2", "Q3", "Q4", "Q5 (most POC)"])
    g = p.groupby("q_poc", observed=True)
    t = pd.DataFrame({
        "tracts": g.size(),
        "72h tickets / 1k spaces / yr": g.t72.sum() / g.spaces.sum() / ny * 1000,
        "  of which dwelling-type": g.t72_dwelling.sum() / g.spaces.sum() / ny * 1000,
        "  of which other vehicles": g.t72_car.sum() / g.spaces.sum() / ny * 1000,
        "dwelling share of 72h": g.t72_dwelling.sum() / g.t72.sum(),
        "other-vehicle 72h per 100 requests": g.t72_car.sum() / g.csr72.sum() * 100,
        "RVs ticketed for other reasons / 1k spaces / yr": g.rv_other_tix.sum() / g.spaces.sum() / ny * 1000,
        "encampment requests / 1k spaces / yr": g.encampment_req.sum() / g.spaces.sum() / ny * 1000,
    })
    md += ["## By tract quintile of residents of colour (2020 Census)", "", t.round(2).to_markdown(), ""]

    # models
    base = ["poc_10pp"]
    md += ["## Models", "",
           "IRR for +10 points residents of colour. Density splines + curb mix throughout; errors clustered by "
           "Community Reporting Area. 'Residency controls' = log RV presence (RVs ticketed for other reasons per "
           "curb space) and log encampment requests per curb space.", "",
           "| outcome | exposure | income | residency controls | tracts | IRR | 95% CI | p |",
           "|---|---|---|---|---|---|---|---|"]
    rows = []
    for y, e in [("t72", "spaces"), ("t72_car", "spaces"), ("t72_dwelling", "spaces"), ("t72", "csr72"),
                 ("t72_car", "csr72")]:
        for inc in (False, True):
            for res in (False, True):
                s = p[p[e] > 0].dropna(subset=["log_income"])
                cols = base + (["log_income"] if inc else []) + (["log_rv_presence", "log_encampment"] if res else [])
                X = pd.concat([s[cols], splines(s, ["log_pop_density", "log_jobs_density"]),
                               s[["paid_share", "rpz_share"]]], axis=1)
                try:
                    m = nb(s[y], X, s[e], s.cra.cat.codes)
                    r = irr(m, cols)
                    v_ = r["poc_10pp"]
                    md.append(f"| `{y}` | `{e}` | {'yes' if inc else 'no'} | {'yes' if res else 'no'} | {len(s)} | "
                              f"{v_[0]:.2f} | {v_[1]:.2f}–{v_[2]:.2f} | {v_[3]:.3g} |")
                    rows.append((y, e, inc, res, *v_, r.get("log_rv_presence"), r.get("log_encampment")))
                except Exception as ex:
                    md.append(f"| `{y}` | `{e}` | {'yes' if inc else 'no'} | {'yes' if res else 'no'} | {len(s)} | "
                              f"did not converge | | |")
    md.append("")
    md += ["Residency controls themselves (IRR per log unit), from the models above:", "",
           "| outcome | exposure | income | RV presence | encampment requests |", "|---|---|---|---|---|"]
    for y, e, inc, res, *_rest in rows:
        if res:
            rv_, enc_ = _rest[-2], _rest[-1]
            md.append(f"| `{y}` | `{e}` | {'yes' if inc else 'no'} | {rv_[0]:.2f} ({rv_[1]:.2f}–{rv_[2]:.2f}) | "
                      f"{enc_[0]:.2f} ({enc_[1]:.2f}–{enc_[2]:.2f}) |")
    md.append("")

    # figure: dwelling vs other 72h rates by quintile
    ax = t[["  of which dwelling-type", "  of which other vehicles"]].plot.bar(stacked=True, figsize=(8, 4.5))
    ax.set_ylabel("72-hour tickets per 1,000 curb spaces / yr"); ax.set_xlabel("")
    ax.legend(["RV / van / bus / trailer", "other vehicles"]); plt.xticks(rotation=0)
    plt.tight_layout(); plt.savefig(os.path.join(a.out, "figures", "rv_72hr_by_quintile.png"), dpi=130); plt.close()

    p.drop(columns=["q_poc"]).to_csv(os.path.join(a.out, "tract_panel_rv.csv"))
    open(os.path.join(a.out, "results_rv.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
