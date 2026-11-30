# Time-limited parking zones: placement and enforcement

Two questions about Seattle's time-limited curb (mostly 2-hour, some 1- and 4-hour; 1,482 pure time-limit block
faces, 12,620 spaces): **(1) where are they, relative to who lives nearby, and (2) how hard are they enforced?**

Code: `fetch_tl_context.py` (data), `tl_build.py` (block-face features, ticket matching), `tl_analysis.py`
(models). Full tables: `C:\SMCData\analysis\results_time_limit.md`, `tl_models.csv`, `figures/tl_stages.png`.

## Design

**Unit: the block face**, not the tract. Time limits are set block by block, so tract averages blur them.

| Measure | Source | Where |
|---|---|---|
| Regulation (time limit, RPZ, paid, spaces, limit length) | SDOT Blockface (current inventory) | block face |
| Race / ethnicity of residents | 2020 Census block counts (full count) | within 1/4 mile of the block face midpoint |
| Income, renter share | ACS 2020–24 block groups, population-weighted | within 1/4 mile |
| Foreign-born, non-citizen, disability | ACS tract | tract |
| Zoning category | Seattle generalized zoning | at the block face |
| Urban centre / village | Seattle Urban Centers and Villages | at the block face |
| Retail and food & drink businesses | Seattle business licences (NAICS 44–45, 722) | within 1/8 mile |
| Jobs (total) | LEHD LODES 2023, block level | within 1/4 mile |
| Arterial class | Seattle Streets (via segment key) | street segment |
| Paid-parking proximity | distance to nearest paid block face; paid spaces within 1/4 mile | — |
| Residential density, block-face length | Census blocks; Blockface | — |
| Officer presence | officer-hours with any *other* ticket within 1/8 mile, 2021–2025 | — |

Confounders enter in stages so it's visible what each explains:
- **M0:** demographics only
- **M1:** + income
- **M2:** + land use (zoning, village, businesses, jobs)
- **M3:** + street and parking context (arterial, paid proximity, density, length; time-limit length in part 2)
- **M4:** + Community Reporting Area fixed effects (compare only within the same neighbourhood)

Errors are clustered by tract, and Benjamini–Hochberg adjustment is applied across the M3/M4 tests. Effects are
per 1 SD of the demographic measure.

**Ticket matching:** 87.8% of 2021–2025 time-limit tickets (passenger vehicles and vans) fall within 150 ft of a
time-limit block face. That validates both the geocoding and the inventory. Most of the remaining 12% are nearest
a paid block face, likely blocks converted to paid since. A 2024–2025-only run checks this.

## 1. Where time-limit zones are

**Raw:** time limits look more common in more-POC areas (2.0% of eligible block faces in the whitest quintile vs
4.6–5.3% in the more-POC quintiles). That's land use. More-POC areas have more commercial zoning (3% → 15% of
block faces) and much more urban-village area (3% → 48%), which is where time limits go.

**Within commercial and mixed-use zones it reverses:**

| Local residents of colour | Q1 (whitest) | Q2 | Q3 | Q4 | Q5 (most POC) |
|---|---|---|---|---|---|
| Commercial / mixed block faces that are time-limited | **41.6%** | 35.0% | 25.5% | 21.3% | **14.6%** |
| Multifamily block faces that are time-limited | 5.2% | 3.3% | 3.0% | 2.4% | 2.3% |
| Single-family block faces that are time-limited | 0.5% | 0.7% | 0.5% | 1.6% | 0.7% |

Models, odds ratio per 1 SD:

| | All eligible block faces, M3 | M4 (area FE) | Commercial / mixed only, M3 |
|---|---|---|---|
| People of colour | 0.88 (0.76–1.02) | 0.99 | **0.73** (0.61–0.87) |
| Black | 0.93 | 0.99 | **0.72** (0.61–0.86) |
| Hispanic / Latino | 0.96 | 0.96 | 0.88 |
| Asian | 0.96 | 1.19 | 0.87 |
| Foreign-born | 0.86 | 0.92 | **0.66** (0.54–0.81) |
| Non-citizens | 0.95 | 0.93 | 0.71 |
| Disability | 0.98 | 1.01 | 0.84 |

- **Across all eligible block faces**, there's no evidence that time limits are placed disproportionately near
  residents of colour once land use and street context are accounted for. Within neighbourhoods (M4) the odds
  ratios are ≈ 1.
- **In commercial districts**, curb near more Black and foreign-born residents is markedly *less* likely to
  be time-limited, even with business density, jobs, village status, arterials, paid-parking proximity and
  income held constant. Commercial curb in those districts is more often left unrestricted.
- **Residential exposure is even:** 64–70% of every group lives within 1/4 mile of a time-limit block face
  (White 69%, Black 67%, Hispanic 70%, Asian 64%).

## 2. How hard time limits are enforced

Time-limit tickets per time-limited space, 2021–2025 (rate ratio per 1 SD):

| | M0 | M1 + income | M3 | M4 (area FE) | 2024–25, M4 | Commercial only, M3 |
|---|---|---|---|---|---|---|
| People of colour | 0.92 | 0.57 | 0.75 | 0.63 | **0.56** | 0.70 |
| Black | 0.84 | 0.70 | 0.87 | 1.01 | 1.16 | 0.77 |
| Asian | 1.17 | 0.64 | 0.82 | 0.69 | 0.72 | 0.84 |
| Foreign-born | 1.09 | 0.79 | 0.81 | 0.82 | 0.89 | 0.74 |
| Non-citizens | 1.35 | 1.04 | 0.79 | 0.80 | 0.84 | 0.74 |

Other enforcement measures (M3; M4 in brackets):
- **Any time-limit ticket in five years:** people of colour 0.71 (0.73); non-citizens **0.75** (0.84). About
  45% of time-limit block faces in the two most-POC quintiles had no time-limit ticket in five years, versus
  31–39% in the whiter quintiles.
- **Officer-hours nearby** (other ticket types): 0.93 (0.89). Officers are around these blocks about as much.
- **Tickets per officer-hour nearby:** 0.82 (0.75); non-citizens 0.81 (0.80).

What this says:
- **There's no sign of heavier enforcement near residents of colour or immigrants.** Once income and land use are
  accounted for, the direction is the opposite: time limits near more-POC and more-Asian, foreign-born and
  non-citizen residents get *fewer* tickets per space. They are more often never ticketed, though officers are
  nearby about as often.
- **Most estimates aren't significant after multiple-testing adjustment.** The direction is consistent across
  specifications, years and the commercial subset; the significant cells are POC 2024–25 M4 (0.56) and
  non-citizens "any ticket" (0.75).
- **Raw (M0) the gradient is flat or mixed.** Income does the work. Lower-income areas get more time-limit
  enforcement per space, and at a given income, more-POC areas get less.

## Reading these results

Time limits are a **curb-management service as well as a burden**. They exist to create turnover for businesses
and short-stay visitors, and they're typically installed in response to requests from business districts. Fewer
time limits, and less enforcement of the ones that exist, in commercial districts near Black and immigrant
residents can be read two ways. Drivers there face less regulation and fewer tickets. Businesses there get less
active curb management. Which reading matters depends on the research question; the data supports the pattern,
not either normative reading.

## Caveats

- **Parking demand isn't measured.** Occupancy drives both the case for a time limit and the number of
  violations. Business density, jobs and paid-parking proximity are proxies. SDOT's annual occupancy counts cover
  paid areas only.
- **Requests aren't measured.** If time limits follow business-district requests, Business Improvement Area
  boundaries (a public layer) are a confounder to add.
- **Current inventory.** Time limits added or removed since 2021 are mis-measured. The 2024–25 run is the check.
- **Enforcement hours** aren't populated in the inventory, so "spaces" doesn't account for differences in
  enforced hours.
- **Residents, not visitors.** Demographics are of people living nearby. In commercial districts many drivers
  are visitors.
- **Officer presence is measured from tickets**, as elsewhere in this analysis.
- **Small groups:** AIAN and NHPI aren't modelled at this scale (too few residents within 1/4 mile of most block
  faces).
