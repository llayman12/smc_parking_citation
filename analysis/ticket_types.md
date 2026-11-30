# Ticket types, enforcement mechanisms, and the analytic frame

Why the tickets are split by mechanism before any disparity analysis, which groups answer which question, and
what the rebuilt analysis finds. Code: `taxonomy.py` (groups and sample), `mechanism_analysis.py` (models).
Results: `C:\SMCData\analysis\results_mechanism.md`, `mechanism_models.csv`, `figures/mechanism_forest.png`.

## Why not pool

A ticket count in a place is roughly **(violations there) × (chance an officer finds and writes them)**.
Disparate *enforcement* concerns the second term. Ticket types differ in what drives each term, so pooling
mixes questions:

- **Trigger:** systematic patrol of regulated blocks, officer discretion on patrol, or a resident complaint.
- **Prevalence:** whether the violation is plausibly as common across neighbourhoods once curb supply and
  density are accounted for.
- **Exposure:** whether the curb where the violation can happen is measured.
- **Vehicle:** RVs and other lived-in vehicles are enforced through vehicle-residency policy (complaints,
  encampment response, *Seattle v. Long*), a different mechanism from ordinary parking.

## Groups (2021–2025, Seattle tracts, passenger vehicles and vans)

| Family | Group | Tickets | Complaint-marked | Mechanism | Question it can answer |
|---|---|---|---|---|---|
| Regulated curb | `paid` | 497,946 | 0% | Systematic patrol of paid blocks; little officer choice | Is enforcement **effort** per regulated space even? |
| | `rpz` | 106,601 | 1% | Same, permit zones | Same |
| | `time_limit` | 65,573 | 1% | Same, time-limited blocks | Same |
| Discretionary | `tabs` | 239,548 | 3% | Officer notices expired / missing registration on any parked car | Discretion, but prevalence tracks owners' finances (median 8 months expired where the date is written) |
| | `safety` | 133,404 | 6% | Hydrant, stop/yield approach, crosswalk, curb ramp, sidewalk, alley, planting strip... | Best test of discretion; prevalence rises with parking scarcity (density controls) |
| | `position` | 37,567 | 2% | Angle/parallel rules, pavement markings, distance from curb | Discretion; smaller |
| Complaint-driven | `72hr` | 13,114 | 53% | Resident complaint → mark → return after 72 h | **Response to complaints**: tickets per resident request |
| | `driveway` | 17,621 | 88% | Resident complaint | Same (general parking requests as the denominator) |
| | `junk` | 958 | 40% | Complaint | Too small to model |
| Context (not used for inference) | `posted_temp` | 251,244 | 10% | Temporary / posted no-parking signs | Exposure (where signs go up: construction, events) unmeasured |
| | `peak` | 48,491 | 1% | Arterial peak-hour restrictions, mostly downtown | Exposure (arterial curb) unmeasured |
| | `load_zone` | 143,532 | 4% | Load, food-truck, car-share and vehicle-class zones; commercial | Reflects commercial activity, little residential relevance |
| Excluded | `special` | — | — | Disabled zones, stadium-event RPZ, scofflaw, parks, municipal property, detached trailer | Special mechanisms |

**Sample steps:** 1,592,286 tickets in Seattle tracts 2021–2025, all SPD and printed. 1,573,015 remain after
dropping RVs/campers, trailers, commercial vehicles (semis, step vans, box trucks, buses...) and unreadable
vehicle styles. 1,555,599 remain after dropping special and unmapped types. Vans stay in; most are minivans and
work vans.

## Designs

| Design | Groups | Outcome / exposure | What it isolates |
|---|---|---|---|
| D1 per exposure | all | tickets / type-specific curb | Overall rate in a neighbourhood |
| Deployment | — | officer-hours present / curb spaces | Where officers spend time |
| D2 given presence | discretionary | tickets / officer-hours present from the officer's *other* ticket types | Ticketing once an officer is there |
| D3 within officer | discretionary | officer × tract, officer fixed effects | Same officer, different neighbourhoods |
| C per complaint | complaint-driven | tickets / resident service requests | Response to the same complaint volume |

Officer presence is the number of distinct officer-hours with at least one ticket in the tract. It is computed
from all SPD tickets, leaving out the outcome's own group. All models include density splines and curb mix,
with errors clustered by Community Reporting Area and run without (A) and with (B) income. P-values are
Benjamini–Hochberg adjusted across all tests in a spec. Measures: 2020 Census race/ethnicity, ACS foreign-born,
non-citizen and disability shares, per 1 SD.

## Findings

1. **Regulated curb: no adverse pattern.** Paid, RPZ and time-limited tickets per regulated space don't rise
   with any protected-class share. Paid parking leans the other way (0.80 per SD foreign-born) but isn't
   significant after adjustment.
2. **Discretionary tickets are higher per curb space in tracts with more residents of colour, Black, AIAN and
   NHPI residents, and residents with disabilities** (tabs 1.22, safety 1.33 per SD for people of colour,
   spec A). Adding income removes this (spec B ≈ 1.05–1.15, none significant).
3. **That gap comes from deployment, not from what officers do once there.**
   - **Deployment:** officer-hours per curb space are 1.22× per SD higher in more-POC tracts (1.26 for
     disability), including away from regulated curb.
   - **Given presence:** tabs 1.01, safety 1.09 (Black 1.10 is the only significant cell).
   - **Within officer:** tabs 1.03, safety 1.05, position 0.96. Disability is the one significant cell
     (1.04 tabs). Non-citizens 0.87 for safety runs the other way.
   - **With income:** deployment and the per-presence rates are all ≈ 1.0.

   Officers spend more time where incomes are lower, which are also the more-POC tracts. Per hour present, they
   write about the same number of discretionary tickets everywhere.
4. **Complaint response for 72-hour violations is the robust disparity.** With RVs, trailers and commercial
   vehicles excluded, tickets per resident 72-hour request are 1.25× per SD in more-POC tracts (1.22 with
   income). The same holds for foreign-born (1.26 → 1.20) and Asian residents (1.25 → 1.20).
5. **Driveway complaints show no such gap** (1.00; 0.91 with income). The 72-hour gap isn't a generic
   feature of complaint-driven enforcement.
6. **Resident complaint volume** (requests per curb space) is modestly higher in Hispanic, AIAN and
   disability-heavy tracts. It isn't higher in Asian or foreign-born tracts, where the 72-hour response gap
   is largest.

## Caveats

- **Presence is measured from tickets.** An officer who patrols without writing anything is invisible, and
  areas with more violations generate more measured presence. Leaving out the outcome group helps but doesn't
  remove this. D2 and D3 may partly condition on the outcome, so read "no gap given presence" as "no evidence of
  a gap", and the deployment finding as "where tickets of all kinds are written". Actual deployment records
  (beat assignments, vehicle GPS) would settle it; they are a public-records request.
- **Ecological.** Tract composition, not drivers (see `protected_classes.md`).
- **Correlated classes.** Race, national origin and citizenship shares move together across tracts.
- **72-hour complaint denominators** count requests, not distinct vehicles. A request can be closed without a
  ticket for legitimate reasons (the car moved, a duplicate), and those reasons could differ by neighbourhood.
  The city's request-closure codes, if available, would test this.
- **Exposure** is today's SDOT curb inventory, applied to every year.
- **"IMPOUND." on a ticket** marks tow eligibility, not an actual tow. Tow records would be needed for impound
  outcomes.

## Next steps this frame suggests

- **72-hour:** follow requests through to outcomes (closure codes, time to response, mark-then-return
  intervals by officer), and look at which officers handle 72-hour requests in which areas.
- **Deployment:** request patrol and beat assignment data. Test whether presence follows complaint volume,
  regulated curb or something else.
- **Tabs:** separate long-expired vehicles (stored or abandoned, closer to the 72-hour mechanism) from recent
  lapses, using the written expiry date.
