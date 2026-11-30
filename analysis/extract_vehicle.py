"""Pulls the vehicle fields printed on each ticket (Vehicle Style, Vehicle Make, Vehicle Color, Reg. Exp)
out of the stored OCR text. They aren't parsed by the pipeline; they let us identify RVs, campers, vans and
trailers (vehicle residency) and expired registrations.

    python analysis/extract_vehicle.py --db C:\\SMCData\\all\\parking.db --out C:\\SMCData\\analysis

Writes vehicles.parquet: citation_number, veh_style, veh_make, veh_color, reg_exp, veh_class.
"""
import argparse, os, re, sqlite3
import pandas as pd

FIELD = {k: re.compile(rf"{p}\s*[:;]?\s*([^\n]*)", re.I) for k, p in
         [("veh_style", r"Vehicle\s+Style"), ("veh_make", r"Vehicle\s+Make"), ("veh_color", r"Vehicle\s+Colou?r"),
          ("reg_exp", r"Reg\.?\s*Exp\.?")]}

# body style -> class; first match wins. Order matters (MOTOR HOME before MOTORCYCLE, TRAILER before TRUCK...).
CLASSES = [
    ("rv",          r"MOTOR\s*HOME|MOTORHOME|\bRV\b|RECR|CAMP|\bMH\b|CMPR|TRAVEL\s*TR|5TH\s*WHEEL|FIFTH"),
    ("trailer",     r"TRAILER|\bTRLR\b|\bTL\b|\bTR\b|SEMI"),
    ("van",         r"\bVAN\b|\bVA\b|VN\b|CARGO|PANEL|STEP\s*VAN|MINIVAN|MINI\s*VAN"),
    ("bus_truck",   r"\bBUS\b|BOX|STAKE|TRACTOR|TRUCK|\bTK\b|DUMP|FLAT"),
    ("motorcycle",  r"MOTORCYCLE|MOTOR\s*CYCLE|\bMC\b|SCOOTER|MOPED"),
    ("pickup",      r"PICKUP|PICK\s*UP|\bPK\b|\bPU\b"),
    ("suv",         r"SPORT\s*UTIL|\bSUV\b|UTILITY|\bUT\b|WAGON|\bSW\b"),
    ("car",         r"DOOR|SEDAN|COUPE|CONVERT|HATCH|\b[24]D\b|\bCP\b|\bCV\b|\bHB\b"),
]


def classify(style):
    s = (style or "").upper()
    if s.startswith("VEHICLE COLO"):   # style line blank, OCR ran on into the next field
        return "unknown"
    if not s.strip():
        return "unknown"
    for name, pat in CLASSES:
        if re.search(pat, s):
            return name
    return "other"


def reclassify(out):
    """Re-run classify() on an existing vehicles.parquet (after editing CLASSES) without re-reading the DB."""
    path = os.path.join(out, "vehicles.parquet")
    df = pd.read_parquet(path)
    df["veh_class"] = df.veh_style.map(classify)
    df.to_parquet(path)
    print(df.veh_class.value_counts().to_string())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=r"C:\SMCData\all\parking.db")
    ap.add_argument("--out", default=r"C:\SMCData\analysis")
    ap.add_argument("--reclassify", action="store_true", help="only re-run the body-style classes")
    a = ap.parse_args()
    if a.reclassify:
        return reclassify(a.out)
    db = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    rows = []
    cur = db.execute("SELECT citation_number, ocr_text FROM citations WHERE status = 'ocr'")
    for i, (cn, text) in enumerate(cur):
        rec = {"citation_number": cn}
        for k, rx in FIELD.items():
            m = rx.search(text or "")
            rec[k] = m.group(1).strip()[:40] if m else ""
        rows.append(rec)
        if i % 500000 == 0:
            print(f"  {i:,}", flush=True)
    df = pd.DataFrame(rows)
    df["veh_class"] = df.veh_style.map(classify)
    df.to_parquet(os.path.join(a.out, "vehicles.parquet"))
    print(df.veh_class.value_counts().to_string())
    print(df.veh_style.str.upper().value_counts().head(60).to_string())


if __name__ == "__main__":
    main()
