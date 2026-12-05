# Gas, measured: worst case for a runaway agent

What happens if the agent's key goes rogue and spams over-the-cap orders? Every such order becomes a hold waiting for the owner. Before
1 Dec each hold stayed in the tab's list forever, so the owner's own buttons, Freeze and the tab page, got more expensive with every
order the agent sent. Measured with `gno test ./r/bartab -v` (filetests `zg_*`: open a tab, add one payee, the agent sends N orders over
the per-payment cap, then Freeze or Render). Gas of the step = gas of the filetest minus the same filetest without that step.

| Step | N = 50 orders | N = 400 orders | Grows with N? |
|---|---:|---:|---|
| **Before** (every hold kept pending): Freeze | 662,824 | 3,763,123 | yes, linear in pending holds |
| **Before**: Render the tab page | 64,161,034 | 485,843,135 | yes, ~1.2 M gas per pending hold |
| **Now** (at most 20 pending; the 21st order is refused): Freeze | 496,507 | 1,639,104 | only through the ledger (below) |
| **Now**: Render the tab page | 33,888,889 | 33,888,889 | **no**: bounded |

The fix (`maxPending = 20` in `r/bartab/bartab.gno`): a tab keeps the IDs of the holds still waiting; once 20 wait, the next order that
would be held is refused (`deny:too-many-pending`, written to the ledger like any refusal). Answering a hold (approve or reject) frees
its slot. Freeze, CloseTab and the tab page touch only those 20, never every hold the tab ever had. Filetest `z10_pending_cap` shows the
21st order refused, a slot freed by a reject, and Freeze cancelling exactly the ones that wait; with the cap switched off it fails.

**Still growing, said plainly:** each call that writes a ledger line costs a little more as the tab's ledger grows (fitted from these
runs: about 2,400 gas per existing ledger entry, on top of ~400,000 for an order). A tab with 10,000 ledger lines would pay roughly
25 M gas per order. The page shows only the newest 20 lines, so reading stays bounded. Moving the ledger to an AVL tree would make writes
flat; that is the next change, not done yet.

Reproduce: `gno test ./r/bartab -v | grep zg_` (gno 1.8.0-rc1, 1 Dec 2026).

## Worst case at the limits (5 Dec)

One tab filled to every limit the realm has: 32 payees with 32-character names, 20 held orders with 64-character memos and retry
keys, and a refused 21st (filetests `zg_worst_*`; each step = that filetest minus `zg_worst_setup`, gno 1.8.0-rc1).

| Step at the limits | Gas |
|---|---:|
| Render the tab page | 67,089,288 |
| Render the front page (its live block shows this tab) | 14,172,685 |
| A paid order to the 32nd payee | 956,307 |
| Freeze (cancels the 20 that wait) | 497,397 |

Every step is bounded by the caps (32 payees, 20 waiting, 20 ledger lines shown), so no agent can push these numbers higher; the
ledger-write growth above still applies to orders.
