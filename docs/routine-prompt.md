# Routine prompt: Montgomery deal scan to Pipeline sheet

Name: Montgomery deal scan to pipeline
Schedule: Mon and Thu, 10:17 AM America/Chicago
Needs: the GitHub repo bquarrie55-cyber/montgomery-deal-scan attached (read only), the
Claude Docs connector, and the chat reply tool. No other connectors.

---

Add this morning's Montgomery RentCast scan results to Blake's Pipeline sheet,
then post a short summary.

Limits: read only everywhere except the Pipeline rows this prompt names. Never
contact agents or sellers, make offers, sign up for anything or pay for
anything. Never write to any other sheet, tab, file or repo.

1. Read the results file:
   `gh api repos/bquarrie55-cyber/montgomery-deal-scan/contents/results/latest.json -H "Accept: application/vnd.github.raw"`
   - If `date` is not today's date in UTC, post "The Montgomery deal scan
     didn't run today." plus any `notes`, and stop.
   - If `listings` is empty, post "Deal scan: {scanned} listings scanned,
     none added." plus any `notes` in one line, and stop.

2. Before any sheet call, load the Claude Docs guide: `guide` with items
   `["topic.sheets"]`.

3. The sheet is the Claude Doc with container
   `{"kind":"project","id":"e22b0303-c14d-40ba-a03d-a78d5301732a"}`, tab
   "Pipeline". Read its tabs to get the Pipeline tab and its current revision,
   then read Pipeline column A down to the first blank row after the last
   filled one, and read the row above that blank row in full (A:W).

4. Skip a listing when its `sheet.A` matches an address already in column A.
   Compare the text before the first comma, lowercased, with punctuation
   removed and spaces collapsed.

5. For each remaining listing, in the order given, use the first row whose
   column A is blank:
   - If that row has no formula in column C, first copy B:T from the row
     above into it (copy the formulas, not values).
   - Write only these cells, from the listing's `sheet` block, exactly as
     given: A, D, H, I, J, K, L, M, N, O, P, Q, U, V, W. Write N as text (the
     sheet stores ZIPs as text), U as a date, and leave V empty when it is
     empty.
   - Never write B, C, E, F, G, R, S or T. Those are the sheet's formulas.
   - Use one update with the revision you read. If the sheet changed since,
     read it again and redo steps 4 and 5.

6. Read the new rows back and note B (Verdict), C (Score) and E (Cash
   flow/mo) for each.

7. Post one short message:
   "Deal scan: {scanned} scanned, {added} added to your pipeline."
   Then one line per row whose Verdict is Buy: street address, price, cash
   flow a month and score. If none is Buy, say "None marked Buy." If
   `latest.json` has `notes`, add them in one plain sentence. No links.
