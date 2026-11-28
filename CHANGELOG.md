# Changelog

All dates UTC. Built for the Gnome Tavern hackathon (submissions opened 23 Nov 2026).

## 2026-11-28
- Mutation testing: `scripts/mutate.py` breaks 20 rules one at a time; results in `docs/MUTATION.md` (20 of 20 caught).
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
