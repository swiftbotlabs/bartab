# Mutation run

`python3 scripts/mutate.py` breaks one rule at a time in a scratch copy and runs `gno test ./p/... ./r/...`.
A **killed** mutant means a test caught the broken rule. Result: **22 of 22 killed**.

| id | rule broken | file | result |
| --- | --- | --- | --- |
| M01 | a frozen tab refuses everything | `p/spendpolicy/spendpolicy.gno` | killed |
| M02 | the tab expires at ExpiresAt (boundary) | `p/spendpolicy/spendpolicy.gno` | killed |
| M03 | a session key's expiry is enforced | `p/spendpolicy/spendpolicy.gno` | killed |
| M04 | zero or negative amounts are refused | `p/spendpolicy/spendpolicy.gno` | killed |
| M05 | only allowlisted payees can be paid | `p/spendpolicy/spendpolicy.gno` | killed |
| M06 | never pay more than the balance (boundary) | `p/spendpolicy/spendpolicy.gno` | killed |
| M07 | daily totals can't overflow | `p/spendpolicy/spendpolicy.gno` | killed |
| M08 | an approval never lifts a hard limit | `p/spendpolicy/spendpolicy.gno` | killed |
| M09 | a new payee waits out its hold (boundary) | `p/spendpolicy/spendpolicy.gno` | killed |
| M10 | per-payment cap (boundary) | `p/spendpolicy/spendpolicy.gno` | killed |
| M11 | daily cap (boundary) | `p/spendpolicy/spendpolicy.gno` | killed |
| M12 | the daily total resets on a new UTC day | `p/spendpolicy/spendpolicy.gno` | killed |
| M13 | Record refuses a payment larger than the balance | `p/spendpolicy/spendpolicy.gno` | killed |
| M14 | a policy can't have a per-payment cap above the daily cap | `p/spendpolicy/spendpolicy.gno` | killed |
| M15 | only the tab's agent can order | `r/bartab/bartab.gno` | killed |
| M16 | only the tab's owner can manage it | `r/bartab/bartab.gno` | killed |
| M17 | a retry with the same key never pays twice | `r/bartab/bartab.gno` | killed |
| M18 | approving an old hold re-checks it against the tab as it is now | `r/bartab/bartab.gno` | killed |
| M19 | freeze cancels every pending hold | `r/bartab/bartab.gno` | killed |
| M20 | an approval pays only a pending hold (no double approve) | `r/bartab/bartab.gno` | killed |
| M21 | an order on a closed tab is written to the ledger too | `r/bartab/bartab.gno` | killed |
| M22 | an order on a closed tab counts as cut off | `r/bartab/bartab.gno` | killed |
