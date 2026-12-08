# Mutation run

`python3 scripts/mutate.py` breaks one rule at a time in a scratch copy and runs `gno test ./p/... ./r/...`.
A **killed** mutant means a test caught the broken rule. Result: **42 of 42 killed**.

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
| M23 | a swap buys only a token on the tab's swap list | `r/bartab/bartab.gno` | killed |
| M24 | a swap's minimum may not be under the router's quote minus the owner's slippage limit | `r/bartab/bartab.gno` | killed |
| M25 | a swap the pool can't fill is refused and recorded, not reverted | `r/bartab/bartab.gno` | killed |
| M26 | what a swap buys goes to the owner, never the agent | `r/bartab/bartab.gno` | killed |
| M27 | a swap counts against the balance and the daily cap | `r/bartab/bartab.gno` | killed |
| M28 | a plain order can't pay the router (it would just lose the tokens) | `r/bartab/bartab.gno` | killed |
| M29 | approving a held swap re-checks the swap list and the quote | `r/bartab/bartab.gno` | killed |
| M30 | only the tab's agent can order a swap | `r/bartab/bartab.gno` | killed |
| M31 | a swap retry with the same key never swaps twice | `r/bartab/bartab.gno` | killed |
| M32 | a swap route starts at the tab's own token | `r/bartab/bartab.gno` | killed |
| M33 | a swap route ends at the token bought (the one on the swap list) | `r/bartab/bartab.gno` | killed |
| M34 | each pool of a route feeds the next | `r/bartab/bartab.gno` | killed |
| M35 | a route has at most 3 pools | `r/bartab/bartab.gno` | killed |
| M36 | a multi-pool route runs through the router's multi-pool swap | `r/bartab/bartab.gno` | killed |
| M37 | the payee hold is at most 30 days | `r/bartab/bartab.gno` | killed |
| M38 | TabInfo escapes quotes in strings from the chain | `r/bartab/render.gno` | killed |
| M39 | Check answers deny:not-tab-agent to anyone but the tab's agent | `r/bartab/bartab.gno` | killed |
| M40 | Check never tells an agent it may pay the router | `r/bartab/bartab.gno` | killed |
| M41 | Check answers deny:too-many-pending when the hold queue is full | `r/bartab/bartab.gno` | killed |
| M42 | Paused reads the owner's Freeze switch | `r/bartab/bartab.gno` | killed |
