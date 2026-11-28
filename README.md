# Montgomery deal scan

Twice a week (Mon and Thu, 14:17 UTC) GitHub Actions pulls active single-family
listings in Montgomery, AL from RentCast, scores the new ones in the target ZIPs
with the same formula as the Pipeline sheet, and writes the ones scoring 50+ to
`results/latest.json`. A scheduled Claude routine reads that file about an hour
later and adds the rows to the sheet.

## Setup

1. Create a free RentCast developer account and an API key.
2. In this repo: Settings > Secrets and variables > Actions > New repository
   secret. Name it `RENTCAST_API_KEY` and paste the key. Never commit it.
3. Actions tab > Montgomery deal scan > Run workflow, to test.

## What each run does

1. One call to `GET /v1/listings/sale` (Montgomery, AL, Single Family, Active,
   $40K to $140K, 3+ beds, up to 500 results).
2. Keeps listings in `target_zips` that are not already in `seen.json`.
3. First-pass math on each:
   - Rehab by year built: before 1960 $40K, 1960 to 1989 $30K, 1990+ $20K
     (unknown year: $40K, flagged).
   - ARV = list price x 1.35 (flagged "est").
   - Rent = HUD FY2026 Fair Market Rent for the Montgomery MSA by bedrooms
     (flagged "est").
   - Taxes 0.6% of price a year; insurance $1,800 a year.
   - All-in, refi loan, P&I, cash flow, all-in % of ARV, cash left in, score and
     verdict exactly as the Pipeline sheet computes them, plus DSCR
     (rent / (P&I + taxes + insurance)).
4. Ranks by cash flow and, for the top 5, calls the RentCast rent and value
   AVMs, then recomputes. RentCast's value estimate is an estimate of current
   market value from comps, not an after-repair appraisal.
5. Writes `results/latest.json` (listings scoring 50+ only, each with a
   `sheet` block holding the exact cells to write), and commits it with
   `seen.json` and `usage.json`.

## Call budget

`monthly_call_budget` (25) is a hard cap tracked in `usage.json`, which resets
each calendar month. Each run keeps one listings call in reserve for every
scheduled scan left in the month and spreads the rest evenly, at 2 calls per
listing. At 25 calls that is about 8 listings a month with AVM numbers; the
rest keep the first-pass estimates and say so in Notes. Raise the budget only
if your RentCast plan allows it.

## Changing things (runbook)

Everything is in `config.json`. Edit it on GitHub (pencil icon) and commit;
the next run uses it.

- **ZIPs:** `target_zips`. The +10 score bonus comes from
  `sheet_assumptions.score_bonus_zips_text`, which must match Assumptions!B8
  in the sheet (today "36116, 36109").
- **Price band and beds:** `search.price_min`, `search.price_max`,
  `search.bedrooms_min`.
- **Rehab, ARV and rent guesses:** `rehab_by_year_built`,
  `rehab_if_year_unknown`, `arv_fallback_multiple`, `first_pass_rent_by_beds`,
  `tax_rate_of_price`, `insurance_per_year`.
- **Scoring:** `sheet_assumptions` mirrors the sheet's Assumptions tab. If you
  change a blue cell there, change the same value here so the 50+ filter
  agrees with the sheet. `tests/test_math.py` checks the formula against rows
  the sheet scored; the workflow stops if it fails.
- **Your box:** `target_box` (cash flow $200+, cash left in under $15K, DSCR
  1.25+) only sets `meets_box` in the results; it doesn't filter.
- **Schedule:** the `cron` line in `.github/workflows/scan.yml` (UTC). If you
  change the days, change `scheduled_weekdays_utc` (Mon=0 ... Sun=6) too.
- **Rescan a listing:** delete its line from `seen.json`.

Local check without calling RentCast:

```
python scan.py --fixture tests/sample_listings.json
python -m unittest tests/test_math.py
```
