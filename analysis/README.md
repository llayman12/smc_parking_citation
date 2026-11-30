# Analysis

Tract-level analysis of parking enforcement against neighbourhood demographics. Outputs go to
`C:\SMCData\analysis` (not committed: they're derived from the data and the Census files).

```powershell
python analysis\build_tracts.py      # ACS 2020-2024 5-year demographics, LODES jobs, tract polygons, Seattle flag
python analysis\fetch_curb.py        # SDOT Blockface curb inventory summed by tract (the exposure measure)
python analysis\tract_analysis.py    # tract panel, quintile tables, negative binomial models, maps
python analysis\fetch_csr.py         # resident service requests about parked vehicles (72-hour, parking enforcement)
python analysis\complaints_density.py   # 72-hour pipeline, complaint conversion, density specification curves
```

| Output | What it is |
|---|---|
| `tracts.csv`, `tracts.gpkg` | 494 King County 2020 tracts with ACS/LODES covariates; `in_seattle` = >50% of area inside the city (177 tracts) |
| `curb_by_tract.csv` | Curb spaces by type (paid, RPZ, time-limited, unrestricted), curb length, load zones |
| `tract_panel.csv` | One row per Seattle tract: covariates, curb supply, 2021–2025 ticket counts by category |
| `results.md` | Tables and model output (first pass) |
| `csr_parking.parquet`, `csr_by_tract.csv` | Resident requests since 2020 (72-hour/abandoned vehicle, parking enforcement), placed in tracts |
| `tract_panel_72hr.csv`, `results_72hr_density.md` | 72-hour and complaint panel (2022–2025); race/income effects under six density specifications |
| `figures/` | Maps, scatter plots, tickets by year |

## Sources (no API key needed)

- ACS table-based summary files: `www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF`
  (the Census API now requires a key).
- Cartographic boundary files 2024 (tracts, places): `www2.census.gov/geo/tiger/GENZ2024`.
- LEHD LODES 8 workplace area characteristics (jobs by block), latest year available.
- Seattle Customer Service Requests (`data.seattle.gov`, dataset `5ngg-rpne`), Socrata API, no key.
- SDOT Blockface: `services.arcgis.com/ZOyb2t4B0UYuYNYH/ArcGIS/rest/services/Blockface/FeatureServer/1`
  (a current snapshot, applied to every year).

## Method notes

- **Categories** come from the OCR'd violation text, with the SMC section as a fallback (`CATEGORIES`, `CODE_CAT`).
- **Exposure**: paid tickets per paid curb space, RPZ tickets per RPZ space, everything else per curb space.
  99.5% of paid-parking tickets land in tracts with paid spaces, which checks the geocoding.
- **Models**: negative binomial with a log-exposure offset, robust (HC1) errors; first demographics alone,
  then with job density, population density, paid and RPZ share of curb, and renter share.
- **Ecological**: tract demographics describe where a car was parked, not its owner.
- **Controls may be mediators.** Renter share and density are correlated with race; conditioning on them
  answers "same kind of neighbourhood, different demographics", not "total disparity". Report both.
- **Density** is handled six ways in `complaints_density.py` (none; splines of residential and job density;
  + curb mix; + renter share; Community Reporting Area fixed effects; dropping the top-10% job-density tracts),
  plus a model-free check within quartile x quartile density cells. Errors are clustered by Community
  Reporting Area (each tract's area = the mode of its service requests), which also allows for spatial
  dependence. Coarser (tercile) cells leave the higher-POC half ~37% denser in jobs and overstate gaps.
- **72-hour**: 2022–2025 only (enforcement and intake were largely suspended in 2020–21). The ticket's
  complaint note is officer-dependent (0–100% by officer), so the complaint/patrol split is indicative.
