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
| Business Improvement Area (membership, distance) | Seattle OED BIAs (hotel-only Tourism BIA excluded) | at the block face |
| Retail and food & drink businesses | Seattle business licences (NAICS 44–45, 722) | within 1/8 mile |
| Jobs (total) | LEHD LODES 2023, block level | within 1/4 mile |
| Arterial class | Seattle Streets (via segment key) | street segment |
| Paid-parking proximity | distance to nearest paid block face; paid spaces within 1/4 mile | — |
| Residential density, block-face length | Census blocks; Blockface | — |
| Officer presence | officer-hours with any *other* ticket within 1/8 mile, 2021–2025 | — |

Confounders enter in stages so it's visible what each explains:
- **M0:** demographics only
- **M1:** + income
- **M2:** + land use (zoning, village, Business Improvement Area, businesses, jobs)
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

| | All eligible block faces, M3 | M4 (area FE) | Commercial / mixed only, M3 | Commercial outside BIAs, M3 |
|---|---|---|---|---|
| People of colour | 0.87 (0.75–1.01) | 0.99 | **0.75** (0.62–0.89) | **0.74** (0.62–0.89) |
| Black | 0.92 | 1.01 | **0.75** (0.63–0.88) | **0.78** (0.66–0.92) |
| Hispanic / Latino | 0.95 | 0.94 | 0.89 | 0.91 |
| Asian | 0.96 | **1.22** (1.05–1.42) | 0.87 | **0.81** (0.69–0.94) |
| Foreign-born | 0.85 | 0.91 | **0.68** (0.55–0.85) | **0.67** (0.55–0.81) |
| Non-citizens | 0.95 | 0.93 | 0.74 | 0.72 |
| Disability | 0.97 | 1.00 | 0.84 | 0.90 |

- **Across all eligible block faces**, there's no evidence that time limits are placed disproportionately near
  residents of colour once land use and street context are accounted for. Within neighbourhoods (M4) the odds
  ratios are ≈ 1. The exception is Asian residents (1.22): within the same neighbourhood, block faces near more
  Asian residents are somewhat *more* likely to be time-limited.
- **In commercial districts**, curb near more Black and foreign-born residents is markedly *less* likely to
  be time-limited, even with business density, jobs, village status, arterials, paid-parking proximity and
  income held constant. Commercial curb in those districts is more often left unrestricted.
- **Business Improvement Areas don't explain it.** BIAs are property-owner districts that fund and lobby for
  their business district, curb management included. If time limits followed BIA requests, and BIAs were
  concentrated in whiter areas, that would produce the pattern. It doesn't:
  - Only 202 of 1,616 time-limit block faces are inside a BIA. Most BIA curb is paid downtown (Metropolitan
    Improvement District, Pioneer Square, Chinatown-ID), while BIA time limits sit mainly in SODO (105) and the
    West Seattle Junction (41).
  - BIAs aren't concentrated in white areas: Chinatown-ID, the University District and SODO are among the most
    POC.
  - Adding BIA membership and distance moves the estimates by 0.00–0.03.
  - Restricting to commercial block faces *outside* any BIA, the gradient is unchanged: 41% time-limited in the
    whitest quintile vs 14% in the most-POC quintile. Inside BIAs it's at least as steep (74% → 19%; few block
    faces in the whitest cells).
- **Residential exposure is even:** 64–70% of every group lives within 1/4 mile of a time-limit block face
  (White 69%, Black 67%, Hispanic 70%, Asian 64%).

## 2. How hard time limits are enforced

Time-limit tickets per time-limited space, 2021–2025 (rate ratio per 1 SD):

| | M0 | M1 + income | M3 | M4 (area FE) | 2024–25, M4 | Commercial only, M3 | Commercial outside BIAs, M3 |
|---|---|---|---|---|---|---|---|
| People of colour | 0.92 | 0.57 | 0.73 | **0.63** | **0.58** | 0.71 | 0.72 |
| Black | 0.84 | 0.70 | 0.90 | 1.05 | 1.08 | 0.82 | 0.82 |
| Asian | 1.17 | 0.64 | 0.80 | 0.69 | 0.73 | 0.83 | 0.88 |
| Foreign-born | 1.09 | 0.79 | 0.76 | 0.78 | 0.81 | 0.76 | 0.78 |
| Non-citizens | 1.35 | 1.04 | **0.72** | 0.77 | 0.78 | 0.73 | 0.75 |

Other enforcement measures (M3; M4 in brackets):
- **Any time-limit ticket in five years:** people of colour **0.67** (0.72); foreign-born **0.72** (1.03);
  non-citizens **0.71** (0.82). About 45% of time-limit block faces in the two most-POC quintiles had no
  time-limit ticket in five years, versus 31–39% in the whiter quintiles.
- **Officer-hours nearby** (other ticket types): 0.94 (0.89). Officers are around these blocks about as much.
- **Tickets per officer-hour nearby:** 0.81 (0.76); non-citizens 0.79 (**0.77**).

What this says:
- **There's no sign of heavier enforcement near residents of colour or immigrants.** Once income and land use are
  accounted for, the direction is the opposite: time limits near more-POC and more-Asian, foreign-born and
  non-citizen residents get *fewer* tickets per space. They are more often never ticketed, though officers are
  nearby about as often.
- **Many estimates aren't significant after multiple-testing adjustment**, but the direction is consistent
  across specifications, years, the commercial subset and commercial curb outside BIAs. The significant cells
  (bold above):
  - tickets per space for people of colour within neighbourhoods (0.63; 0.58 in 2024–25)
  - tickets per space for non-citizens (0.72)
  - any ticket for people of colour, foreign-born and non-citizen residents (0.67–0.72)
  - tickets per officer-hour for non-citizens within neighbourhoods (0.77)
- **Business Improvement Areas don't change this.** With BIA membership and distance added, the estimates move
  by a few hundredths, mostly toward *less* enforcement.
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
- **Requests are only partly measured.** BIA membership is the organised-district proxy, and it explains none of
  the pattern. Requests from individual businesses, chambers of commerce or neighbourhood groups outside BIAs
  aren't observed. SDOT's request logs, obtainable through a public-records request, would close this.
- **Current inventory.** Time limits added or removed since 2021 are mis-measured. The 2024–25 run is the check.
- **Enforcement hours** aren't populated in the inventory, so "spaces" doesn't account for differences in
  enforced hours.
- **Residents, not visitors.** Demographics are of people living nearby. In commercial districts many drivers
  are visitors.
- **Officer presence is measured from tickets**, as elsewhere in this analysis.
- **Small groups:** AIAN and NHPI aren't modelled at this scale (too few residents within 1/4 mile of most block
  faces).
