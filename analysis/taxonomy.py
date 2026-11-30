"""Ticket taxonomy by enforcement mechanism, and the analytic sample for disparate-enforcement work.
Rationale for each group is in analysis/ticket_types.md.

    python analysis/taxonomy.py --out C:\\SMCData\\analysis

Writes tickets_mech.parquet: one row per OCR'd ticket with
  mech        mechanism group (below)
  family      regulated | discretionary | complaint | context | excluded
  core        True if in the analytic sample: Seattle tract, SPD, printed, 2021-2025, passenger vehicle,
              not a special/excluded type
  veh_group   passenger | van | rv | trailer | commercial | unknown
  tabs_months months between the expiry written in the comment ("EXPIRED TABS 12/2023") and the ticket
and ticket_types.csv (counts and mechanism indicators per group).
"""
import argparse, os, re
import numpy as np
import pandas as pd

# (group, family, violation-text pattern). First match wins, so specific patterns come first.
GROUPS = [
    ("special",        "excluded",      r"DISABLED|HUSKY|EVENT RESTRICTED|SCOFFLAW|PARKED IN PARK|MUNICIPAL PROPERTY|"
                                        r"KEYS IN IGNITION|SERVICING VEHICLE|USE OF STREET FOR|DETACHED TRAILER|"
                                        r"SPECIAL CONDITION|STOPPING AND SECURING"),
    ("72hr",           "complaint",     r"SEVENTY|72\s*\)?\s*HOUR"),
    ("driveway",       "complaint",     r"DRIVEWAY"),
    ("junk",           "complaint",     r"JUNK"),
    ("paid",           "regulated",     r"PAYMENT|PAY STATION|^PKG VIOLATIONS"),
    ("rpz",            "regulated",     r"RESTRICTED PARKING ZONE|\bRPZ\b"),
    ("time_limit",     "regulated",     r"OVERTIME|LONGER THAN TIME|PARKING LONGER"),
    ("tabs",           "discretionary", r"IMPROPER LICENSE|LICENSE DISPLAY"),
    ("safety",         "discretionary", r"HYDRANT|STOP SIGN|YIELD SIGN|CROSSWALK|CURB RAMP|SIDEWALK|PLANTING|PLANTED|"
                                        r"ALLEY|BLOCKING|OBSTRUCT|BUS ZONE|DOUBLE PARK|INTERSECTION|FIRE LANE|"
                                        r"RAILROAD|CURB BULB|CLEAR ROADWAY|TRAIL|BIKE|WALL OR FENCE"),
    ("position",       "discretionary", r"ANGLE PARKING|PARALLEL|PAVEMENT MARKING|STALLS AND SPACES|PARKING ON\b|"
                                        r"FROM CURB"),
    ("posted_temp",    "context",       r"PROHIBITED AREA|TOW AWAY|TEMPORARY NO PARKING"),
    ("peak",           "context",       r"PEAK"),
    ("load_zone",      "context",       r"LOAD|CLASS OF VEHICLE|FOOD VEHICLE|SHUTTLE|CAR SHAR|CARPOOL|TYPE OF VEHICLE|"
                                        r"TAXI|CHARGING|MUSIC VENUE|COMMERCIAL AND LARGE"),
]
FAMILY = {g: f for g, f, _ in GROUPS}
# SMC section -> group, for tickets whose violation text didn't OCR (11.72.065 is avoided: OCR collides
# 'class of vehicle' and 'disabled parking' on it)
CODE = {"11.76.015": "paid", "11.76.001": "paid", "11.72.351": "rpz", "11.72.352": "special",
        "11.72.260": "time_limit", "11.72.268": "time_limit", "11.76.602": "time_limit", "11.72.145": "tabs",
        "11.72.440": "72hr", "11.72.110": "driveway", "11.72.500": "junk", "11.72.160": "safety",
        "11.72.168": "safety", "11.72.370": "safety", "11.72.465": "safety", "11.72.320": "safety",
        "11.72.360": "safety", "11.72.020": "safety", "11.72.080": "safety", "11.72.050": "safety",
        "11.70.020": "position", "11.70.040": "position", "11.70.640": "position", "11.72.290": "position",
        "11.72.330": "posted_temp", "11.72.410": "posted_temp", "11.72.300": "peak", "11.72.075": "load_zone",
        "11.72.285": "load_zone", "11.72.215": "load_zone", "11.72.067": "load_zone", "11.72.435": "load_zone",
        "11.72.195": "load_zone", "11.23.400": "special", "11.30.040": "special", "11.72.430": "special"}

COMMERCIAL = r"SEMI|TRACTOR|STEP VA|\bBOX\b|FLATBED|DUMP|TOW TRUCK|\bBUS\b|HEARSE|LIMO|AMBULANCE|BOAT\b"


def vehicle_group(cls, style):
    s = style.str.upper().fillna("")
    g = pd.Series("passenger", index=cls.index)
    g[cls.eq("van")] = "van"
    g[s.str.contains(COMMERCIAL)] = "commercial"
    g[cls.eq("trailer")] = "trailer"
    g[cls.eq("rv")] = "rv"
    g[cls.isin(["unknown"]) | cls.isna()] = "unknown"
    return g


def tabs_months(comment, when):
    m = comment.str.upper().str.extract(r"TABS?\s*(?:EXP\w*\s*)?(\d{1,2})\s*/\s*(\d{2,4})")
    mo = pd.to_numeric(m[0], errors="coerce")
    yr = pd.to_numeric(m[1], errors="coerce")
    yr = yr.where(yr >= 100, yr + 2000)
    ok = mo.between(1, 12) & yr.between(1990, 2030)
    t = when.dt.year * 12 + when.dt.month
    out = (t - (yr * 12 + mo)).where(ok)
    return out.where(out.between(-1, 600))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=r"C:\SMCData\parking_citations.csv")
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    a = ap.parse_args()
    cols = ["citation_number", "citing_agency", "ticket_format", "violation_date", "violation", "smc", "fine",
            "public_comments", "officer_id", "plate_state", "geoid_tract"]
    df = pd.read_csv(a.csv, dtype=str, keep_default_na=False, usecols=cols)
    df["when"] = pd.to_datetime(df.violation_date, utc=True, errors="coerce").dt.tz_convert("America/Los_Angeles")
    df["year"] = df.when.dt.year
    label = df.violation.str.replace(r"^[\d\.A-Z]*\s*\|\s*", "", regex=True).str.upper()
    code = df.smc.str.extract(r"(11\.\d\d\.\d{3})")[0]
    mech = pd.Series(pd.NA, index=df.index, dtype="object")
    for g, _, pat in GROUPS:
        mech[mech.isna() & label.str.contains(pat, regex=True)] = g
    df["mech"] = mech.fillna(code.map(CODE)).fillna("unmapped")
    df["family"] = df.mech.map(FAMILY).fillna("excluded")
    df["complaint"] = df.public_comments.str.upper().str.contains(r"COMPLAINT|CSR\b", regex=True)

    v = pd.read_parquet(os.path.join(a.out, "vehicles.parquet"), columns=["citation_number", "veh_class", "veh_style"])
    df = df.merge(v, on="citation_number", how="left")
    df["veh_group"] = vehicle_group(df.veh_class, df.veh_style)
    df["tabs_months"] = np.where(df.mech.eq("tabs"), tabs_months(df.public_comments, df.when), np.nan)

    tr = pd.read_csv(os.path.join(a.out, "tracts.csv"), dtype={"geoid": str}).set_index("geoid")
    seattle = set(tr.index[tr.in_seattle])
    df["core"] = (df.geoid_tract.isin(seattle) & df.citing_agency.eq("Seattle Police Department") &
                  df.ticket_format.eq("printed") & df.year.between(2021, 2025) &
                  df.veh_group.isin(["passenger", "van"]) & ~df.family.eq("excluded"))
    keep = ["citation_number", "when", "year", "mech", "family", "core", "complaint", "veh_group", "veh_class",
            "officer_id", "plate_state", "geoid_tract", "fine", "tabs_months", "citing_agency", "ticket_format"]
    df[keep].to_parquet(os.path.join(a.out, "tickets_mech.parquet"))

    # summary of the sample definition and each group
    w = df[df.year.between(2021, 2025) & df.geoid_tract.isin(seattle)]
    steps = [("Seattle tract, 2021-2025", len(w))]
    w1 = w[w.citing_agency.eq("Seattle Police Department")]; steps.append(("issued by SPD", len(w1)))
    w2 = w1[w1.ticket_format.eq("printed")]; steps.append(("printed (handwritten have no parsed fields)", len(w2)))
    w3 = w2[w2.veh_group.isin(["passenger", "van"])]; steps.append(("passenger vehicles and vans (no RV, trailer, commercial, unknown)", len(w3)))
    w4 = w3[~w3.family.eq("excluded")]; steps.append(("not a special/unmapped type", len(w4)))
    print("\n".join(f"{n:>10,}  {s}" for s, n in steps))
    vg = pd.crosstab(w2.mech, w2.veh_group)
    print(vg.to_string())
    g = w4.groupby("mech")
    t = pd.DataFrame({"family": g.family.first(), "tickets": g.size(), "complaint_marked": g.complaint.mean(),
                      "officers": g.officer_id.nunique(), "van_share": g.veh_group.apply(lambda s: (s == "van").mean())})
    t = t.sort_values(["family", "tickets"], ascending=[True, False])
    t.to_csv(os.path.join(a.out, "ticket_types.csv"))
    pd.DataFrame(steps, columns=["step", "tickets"]).to_csv(os.path.join(a.out, "sample_steps.csv"), index=False)
    vg.to_csv(os.path.join(a.out, "vehicle_by_group.csv"))
    print(t.round(3).to_string())
    tm = w4[w4.mech.eq("tabs")].tabs_months
    print(f"tabs with a written expiry: {tm.notna().mean():.1%}; months expired quartiles {tm.quantile([.25, .5, .75]).tolist()}")


if __name__ == "__main__":
    main()
