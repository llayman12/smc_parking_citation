# Parking enforcement data and Washington's protected classes

How the Seattle parking-citation data lines up with the classes Washington law protects: which classes the
data can speak to, how reliably, and what the first results show. Built on the class list in
`wa_protected_classes.csv` (legal review, 2026-11-30). **Not legal advice.** Items marked *verify* need a
lawyer or a primary source before anyone relies on them.

Results: `C:\SMCData\analysis\results_protected_classes.md` (models), `results_rv.md` (vehicle residency).
Code: `protected_classes.py`, `rv_analysis.py`, `build_tracts.py` (measures).

---

> **Superseded in part (2026-11-30):** the results in sections 4-5 pool ticket types and include RVs. The rebuilt,
> mechanism-based analysis is in [ticket_types.md](ticket_types.md); use it for findings. Sections 1-3 (what the
> data can say, legal frames, measurability) still apply.

## 1. What the data can and can't say

**There is no individual protected-class information in the tickets.** A ticket records the location,
violation, plate, vehicle make/style/colour and officer, not the driver or the registered owner's race,
national origin, disability or anything else protected. Every result below is **ecological**: it compares
enforcement in tracts with different resident compositions. That supports statements like "tickets per curb
space are higher where more residents are foreign-born", not "foreign-born drivers are ticketed more". The
people ticketed in a tract are often not its residents (commuters, visitors), especially in commercial areas.

**The design detects patterns of impact, not intent.** Rates are compared after accounting for curb supply
and neighbourhood density; nothing here observes why an officer wrote a ticket or where patrols were sent.

## 2. Which legal frames could reach parking enforcement

Parking enforcement is a municipal government function, which narrows the frames in the class list:

| Frame | Reaches parking enforcement? | Notes |
|---|---|---|
| WLAD public accommodations (`PA`, RCW 49.60.215) | **Possibly (verify)** | Whether a city's enforcement activity is a "place of public accommodation" is not settled by the statute text in the handoff. The PA classes are listed in §3. |
| WA Const. Art. I §12 / federal equal protection (`STATE`) | Yes, as state action | Equal-protection claims generally require discriminatory **intent**; a disparity alone isn't enough. |
| Title VI of the Civil Rights Act (federal funding recipients) | Possibly (verify) | Race, colour, national origin. Agency disparate-impact enforcement has shifted with recent federal policy (verify current status). |
| Seattle ordinances (SMC 14.06 public accommodations; RSJI policy) | Verify | Seattle adds classes beyond state law; whether they bind the city's own enforcement needs checking. |
| I-200 (RCW 49.60.400) | No | Public employment, education and contracting only. |
| Hate crime (RCW 9A.36.080) | No | Criminal conduct by individuals. |
| **Not a protected class, but directly relevant:** *City of Seattle v. Long* (WA Supreme Court, 2021) | Yes | Held that a vehicle used as a home can be protected by the Homestead Act and that impound costs for a 72-hour violation can be an excessive fine (Const. Art. I §14). It bears on 72-hour impounds of RVs and other lived-in vehicles (§5). |

Classes in the CSV that don't apply in the `PA` domain, so they are left out: age 40+ (employment only),
marital status (not PA), families with children (housing only), source of income (rental housing only).
Homelessness is protected only in K-12 schools; it's analysed in §5 as a possible explanation, not as a class.

## 3. Class by class: what can be measured

| Class (PA domain) | Measure used | Source | Reliability at tract level | Used? |
|---|---|---|---|---|
| Race / colour | Share of residents of colour; Black, Asian, AIAN, NHPI, multiracial shares | **2020 Census (P.L. 94-171)** | Full count, no sampling error | Yes |
| Ethnicity | Hispanic / Latino share | 2020 Census | Full count | Yes |
| National origin | Foreign-born share; limited-English households (proxy) | ACS 2020–24 | Foreign-born good (median CV 20%); limited English poor (median CV 59%) | Yes; limited English flagged |
| Citizenship / immigration status | Non-citizen share (citizenship only; immigration status isn't in the ACS) | ACS 2020–24 | Fair (median CV 32%) | Yes, as a proxy |
| Disability | Share with an ACS disability | ACS 2020–24 | Fair (median CV 23%); the ACS definition is **narrower** than WLAD's | Yes, flagged |
| Veteran / military status | Veteran share of adults | ACS 2020–24 | Poor (median CV 40%) | Yes, flagged |
| Sex | Male share is available, but tract sex ratios say nothing about who parks there | — | — | **No** (not meaningful ecologically) |
| Creed / religion | County-level adherent counts only (one county) | U.S. Religion Census | No tract variation | **No** |
| Sexual orientation, gender expression / identity | No tract-level data | — | — | **No** |
| Service-animal use, HIV / hepatitis C | No tract-level data | — | — | **No** |

**Why race comes from the 2020 Census, not the ACS:** ACS tract estimates for Black and Hispanic residents
have coefficients of variation above 30% in 84% and 72% of Seattle tracts. ACS and Census shares correlate
only 0.65 for Hispanic residents, and 0.11 and 0.03 for AIAN and NHPI residents. Noisy measures bias results
toward "no effect".

**The measures move together.** Across tracts, people-of-colour share correlates 0.82 with foreign-born
share, and Asian share 0.89 with foreign-born and 0.78 with non-citizen share. At tract level these are close
to one dimension. The data **cannot** separate race from national origin from citizenship; a model with all
groups at once is underpowered (see results file).

## 4. Results (2021–2025 tickets; 72-hour 2022–2025)

Negative binomial models per 1 SD higher share, with curb supply as the exposure. Density splines and curb mix
are included throughout, with errors clustered by Community Reporting Area. P-values are adjusted for the 96
tests in each specification (Benjamini–Hochberg). Spec A leaves income out; spec B adds it.

| Measure | All tickets A → B | 72-hour per curb space A → B | 72-hour per complaint A → B |
|---|---|---|---|
| People of colour | **1.28** → 1.01 | **1.40** → **1.34** | **1.26** → **1.23** |
| Black | 1.20 → 1.02 | **1.37** → **1.29** | **1.18** → 1.11 |
| Hispanic / Latino | 1.27 → 1.05 | **1.39** → **1.30** | **1.13** → 1.07 |
| Asian | **1.26** → 1.00 | **1.24** → 1.12 | **1.25** → **1.20** |
| AIAN | 1.11 → 1.01 | **1.28** → **1.20** | 1.08 → 1.01 |
| NHPI | **1.23** → 1.02 | **1.31** → **1.22** | **1.16** → 1.10 |
| Foreign-born | **1.27** → 1.03 | **1.47** → **1.36** | **1.29** → **1.23** |
| Non-citizens | 1.32 → 1.14 | **1.39** → **1.35** | **1.28** → **1.24** |
| Disability | **1.24** → 1.03 | **1.24** → 1.12 | **1.10** → 0.99 |
| Veterans | 0.91 → 0.90 | 0.99 → 0.93 | 1.01 → 0.99 |

(**bold** = significant after the multiple-testing adjustment)

What this says:

1. **Before income is accounted for, tickets per curb space are higher in tracts with more residents of
   colour, foreign-born residents, non-citizens and people with disabilities**, for most violation types
   (all tickets, tabs, safety, posted signs). Effects are about 1.2–1.5× per SD.
2. **For most violation types, adding income removes the gap.** Income is not a protected class, but a gap
   that runs through income is still a gap in impact. Whether income is a confounder or the pathway is a
   framing choice for the write-up, so report both.
3. **The 72-hour rule is the exception.** For race/ethnicity, national origin and citizenship, the 72-hour
   gap survives income, density, curb mix, neighbourhood fixed effects and the residency controls in §5.
   Resident complaints are no higher in these tracts once density is accounted for, but a complaint there is
   more likely to end in a ticket (and an impound).
4. **Disability** shows a gap before income and none after; its ACS measure is narrower than the legal
   definition.
5. **Veterans** show no pattern (and the measure is noisy).
6. **Paid parking and RPZ show no adverse pattern for any class.** These are the most rule-bound,
   meter-and-permit enforcement types.

**Correction to the first density write-up:** it said most of the race gap in all tickets was density.
Those models also included income. Density and curb mix alone leave a 1.28× per SD gap; density **plus
income** removes it.

## 5. Does vehicle residency explain the 72-hour gap? No.

Each ticket's printed `Vehicle Style` identifies RVs and campers (`RECR VEH`, `CAMPER`, `PICKUP W/ CAMP`),
vans, buses and trailers. In 2022–2025:

- RVs/campers are **13.5% of 72-hour tickets vs 0.3% of all other tickets** (45×). With vans, buses and
  non-boat trailers, likely-dwelling vehicles are 27% vs 4.6%.
- **The race gap is the same for ordinary cars as for dwelling-type vehicles:** 1.20–1.23× per 10 points
  residents of colour for non-dwelling vehicles, 1.21 for dwelling-type.
- Adding tract-level residency controls barely moves it (1.23 → 1.19 without income, 1.19 → 1.17 with).
  The controls are RVs ticketed for other violations, as a measure of RVs parked there, and "Unauthorized
  Encampment" service requests. Per complaint: 1.15 → 1.15.
- The most-POC fifth of tracts has the **lowest** dwelling-vehicle share of 72-hour tickets (21%, same as the
  whitest fifth). Its other-vehicle tickets per 100 complaints are about double the whitest fifth's (8.4 vs 4.0).

Vehicle residency is a large part of 72-hour enforcement in its own right, which matters under
*Seattle v. Long*, but it isn't what produces the race/national-origin gap.

## 6. Limits and next steps

- **Ecological inference** (§1). Owner-level data would be needed for individual claims: registered-owner
  addresses from WA DOL plate records, which would need a records request and IRB review.
- **Complaint marking on tickets is officer-dependent** (0–100% by officer), so "complaint" vs "patrol" splits
  are indicative only. The service-request data is the better complaint measure, but it can't be linked to
  individual tickets.
- **Curb supply** is today's SDOT inventory, applied to every year.
- **Correlated classes** (§3) can't be separated at tract level; block-group data would add some resolution.
- **Officer and beat**: whether the 72-hour gap comes from specific officers or patrol assignments is the
  obvious next question (116 officers wrote 72-hour tickets; the top 5 wrote 43%).
- **Local law layer**: Seattle's added classes (SMC 14.06) aren't modelled; most have no tract-level data.
