# Changelog

All dates UTC. Built for the Gnome Tavern hackathon (submissions opened 23 Nov 2026).

## v6 tools (2026-12-08; the realm is unchanged, still bartabv6)
- bartab-mcp 0.4: **`bartab_check(to, amount)`**, read only, asks the realm's `Check` before an order. Live: on `bartabv6`
  tab 2 Claude asked before paying a supplier whose address was still in its 24 h hold, got `hold:payee-hold` and sent nothing.
- `scripts/ask_check.py`: anyone can ask a live tab's `Check` from the public RPC, no keys, nothing installed.
- `scripts/check_live.py --skip route,payee-hold` for runs without those steps (printed as SKIP, never PASS);
  `scripts/swap_setup.sh` reads v5+ `TabInfo` and takes `ALSO=<second token>`.
- Mutation run: 42 of 42 (4 new mutants on `Check`/`Paused`). Two survived at first (Check about the router, Check with a
  full queue); z19 now covers both.
- README: test counts brought up to date (19 scenario filetests, 4 of them swaps), link to green CI runs; v6 tab 2 is the main
  live link; demo film v11 (2:48) of that run.

## v6 (deploys as bartabv6)
- **Public `Check(tab, agent, payee, amount)`**: any wallet, bot or realm can ask what an order would get (allow / hold /
  deny + the ledger's reason code) without moving anything; same rules and order as `Order`, never panics. `Paused(tab)`
  reads the owner's pause switch (`Freeze`).
- **`r/counter`**: a second realm that calls `bartab.Check` before it takes an agent's order (a shop that will not start work
  for an agent whose tab would not pay it).
- Tests: z19 (Check agrees with Order on 14 orders and changes nothing), counter z1 (cross-realm calls: payee hold, allow,
  over-per-payment, not-tab-agent, frozen).

## v5 (deploys as bartabv5)
- **Multi-pool swaps**: `SwapRouteOrder` buys through up to 3 Gnoswap pools (e.g. GNS -> wugnot -> tUSD) with the router's
  `ExactInSwapRoute`. The route must start at the tab's token, chain each pool into the next and end at a token on the swap
  list; the floor is the router's quote of the whole route. Same policy as a one-pool swap.
- **Configurable payee hold**: `SetPayeeHold` (owner, 0 to 30 days) for payees added or changed from then on; an address
  already waiting keeps its own time.
- **Human units**: every amount on the pages and in new ledger notes is shown with the token's decimals (4.172117 GNS);
  wugnot (0 decimals on chain, 1:1 with ugnot) is shown in GNOT.
- **`TabInfo(tab)`**: the tab as JSON for apps. **Owner web app** (`app/`): reads it over the RPC, signs in Adena.
- bartab-mcp 0.3: `via_token` / `via_fee_tier` on quote and swap. SECURITY.md: a threat model table (attack, rule, test).
- Tests: 18 scenario filetests (z16 routes + payee hold + TabInfo, z17/z18 hold limits); mutation run 38 of 38.

## v4 (deploys as bartabv4)
- **Token tabs**: `OpenTokenTab` / `TopUpToken` open and fund a tab with any GRC20 token in `gno.land/r/nt/grc20reg`
  (wugnot, GNS, ...); payments, refunds and closing move the token through the registry as the realm. Caps are in the
  token's base units; the pages show the unit.
- **Swaps on Gnoswap**: `AllowSwap` / `DisallowSwap` (owner) and `SwapOrder` (agent). A swap is checked like a payment to
  the router (which must be a payee), plus the swap list and a floor under the router's own on-chain quote; the router is
  approved for the exact amount and reset to 0; balances are measured before and after; the bought tokens go to the owner.
  A held swap is re-checked when approved. A plain `Order` to the router is refused (`router-is-for-swaps`).
- Filetests z13 (wugnot tab: pay, swap, retry, refusals, stale approval, close) and z14 (approved swap hold, Freeze, a GNOT
  tab can't swap, pages); they run swaps through Gnoswap's router proxy with a test-only implementation behind it
  (`dev/gnoswap-mock/vmock`, never deployed). 7 new mutants (swap rules).
- bartab-mcp 0.2: `bartab_quote` (the router's own quote, read only) and `bartab_swap`; status shows the unit and the swap list.
- `scripts/swap_setup.sh` (owner side of a token tab, live) and `scripts/check_live.py` (one command, read only, checks a live
  token tab from the public RPC).
- Home page: a "swaps" column; GNOT and token totals listed separately.
- The realm's home page labels its summary table "Totals across all N tabs" (closed tabs included), so it no longer reads as
  one tab's numbers next to that tab's own ledger. Render only; no rule or state change. Not on onyx yet (bartabv3 keeps the old label).
- "Spent today" names the UTC day it counts and says the cap resets at 00:00 UTC; the home page explains "held" and
  "cut off". Render only. bartab-mcp reads both the old and the new label (test fixture updated).
- README: a 60-second judge quickstart at the top; v1 and v2 moved to an Archive table (superseded, kept live for the record).

## 2026-12-07 (v5 text, no realm change)
- `mcp/bartab_mcp.py` (bartab-mcp): an MCP server, stdio, standard library only, with three tools bound to one tab (order,
  tab status, ledger). Offline tests `mcp/test_bartab_mcp.py`; end-to-end test against gnodev `mcp/e2e_gnodev.py`
  (paid, held, refused, retry, ledger, bad input refused before any tx).
- CI (`.github/workflows/ci.yml`): builds gno from the v1.8.0 and v1.7.1 release tags (each pinned to its commit), runs
  `gno test` on every package, the realm differential test (1,000 sequences on v1.8.0, 100 on v1.7.1), the mutation run
  (and fails if `docs/MUTATION.md` differs) and the MCP tests. README badge.
- README: credits what session keys and gnomcp already offer (scoped paths, spend limit, expiry) and lists what Bar Tab adds;
  one mutation count (22 of 22); differential-test numbers split by level (package 1,000 sequences / 14,192 orders; realm
  1,000 sequences / 27,094 calls, 100 of them in plain `gno test`); `pocketv3` linked as the second realm live on the
  testnet; a one-link OpenTab form. SECURITY: the unscripted "10 of 10" package mutants dropped (not reproducible from the
  repo); MCP server notes.

## 2026-12-06 (v3)
- Fix: an order on a closed tab is now written to the ledger and counted as cut off, like every other refusal (the gap the
  differential test found on 5 Dec). New filetest `z12_closed_tab_ledger` failed on the old code and passes on the fix; the
  difftest model drops its exception, and a seventh planted bug (the old behaviour) is caught. Full re-run: 1,000 sequences,
  27,094 calls, 0 mismatches.
- `scripts/mutate.py`: M19's anchor had gone stale with the 20-order cap (the script stopped before running); fixed, and two
  mutants added for the closed-tab rule (22 in all).
- v3 paths (`SUFFIX=v3 scripts/deploy.sh`): `p/<ns>/spendpolicyv3`, `r/<ns>/bartabv3`, `r/<ns>/pocketv3`. v1 and v2 stay live, labelled in the README.

## 2026-12-05
- Differential test of the whole realm: `difftest/` (Python model of the realm, random edge-aimed call sequences, one-command
  runner). 1,000 sequences, 27,094 calls, 0 mismatches; 6 of 6 planted bugs caught. The first 100 sequences run in `gno test`
  (`zd_diff_00`). The first run found that an order on a closed tab writes no ledger line; README Limits now says so.
- `zg_worst_*` gas filetests: one tab at every limit (32 payees, 20 waiting, longest memos); numbers in docs/GAS.md.

## 2026-11-28
- Mutation testing: `scripts/mutate.py` breaks 20 rules one at a time; results in `docs/MUTATION.md` (20 of 20 caught then;
  22 of 22 since v3).
  The first run found an untested rule (Freeze cancelling pending holds); added `z8_freeze_cancels_holds`.
- Property tests for `spendpolicy` (4 tests x 4,000 random policies, balances and orders).
- `z9_tabs_are_isolated`: two tabs, same idempotency key, separate daily totals, freeze and agent rights per tab.
- `r/pocket`: a second realm built on `p/spendpolicy` (several spenders, per-spender limits, "ask the owner" instead of a queue).
- `scripts/agent_run.py`: a real language-model agent ordering from a tab through one tool.
- README: live onyx links, a real screenshot of tab 1, corrected test counts (18 unit tests, not 20).

## 2026-11-26
- `p/spendpolicy` (Check / Record / Validate) with unit tests; `r/bartab` realm (tabs, payees with holds, caps, approvals,
  freeze, idempotency keys, session-key expiry, ledger + events) with filetests; mutation checks by hand; SECURITY.md.
- `scripts/deploy.sh` (renames the namespace in a temp copy, re-tests, deploys) and `scripts/demo.sh` (the whole story).
- Deployed `p/spendpolicy` and `r/bartab` to the Gno.land testnet (onyx-1) under our address namespace; one demo run
  (9 decisions as expected; ledger on the tab 1 page).
