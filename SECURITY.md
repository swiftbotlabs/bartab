# Security model

Bar Tab holds other people's coins and takes orders from a key the owner does not fully trust (an AI agent, a bot, a
session key). These are the rules the realm follows and the tests that pin them.

## Threat model

**What is protected:** the tokens on each tab, and the owner's say over where they go. **Trusted:** the owner key, the Gno
VM, the grc20 registry, and Gnoswap's router to do what its code says (its effect is bounded anyway, see the last row).
**Not trusted:** the agent key and anything that can talk to the agent (web pages, emails, other agents: prompt
injection), payees, other realms, and pool prices. Each row: the attack, the rule that stops it, and the test that fails
if the rule is removed (mutant ids are in [docs/MUTATION.md](docs/MUTATION.md)).

| The agent (or whoever steers it) tries to | What the realm does | Pinned by |
|---|---|---|
| pay a stranger, e.g. an address from a phishing invoice | refused: only the owner's payees can be paid (`deny:unknown-payee`) | M05, z1 |
| swap the owner's payee for its own address | it can't: only the owner calls `SetPayee`; a new or changed address waits out the owner's payee hold (`SetPayeeHold`, up to 30 days) and is only held until then | M09, M16, z4, z16 |
| drain the tab with many small payments, or one big one | per-payment and daily caps; anything over waits for the owner, at most 20 waiting | M10, M11, z10 |
| sell at a junk price ("market maker" asks for min_out 1) | refused: the minimum can't be under the router's own on-chain quote, read in the same transaction, minus the owner's slippage limit | M24, z13, z16 |
| buy a token the owner never chose, or route through one to reach it | refused unless the token bought is on the swap list; a route must start at the tab's token, chain each pool into the next and end at the listed token, at most 3 pools | M23, M32-M35, z16 |
| keep what a swap bought | it never holds it: the bought tokens go to the owner in the same call | M26 |
| pay twice by retrying | the same retry key returns the first answer and moves nothing | M17, M31 |
| keep ordering after the owner pulls the plug | `Freeze` refuses every later order and cancels every waiting one, in one call; a closed tab refuses and logs | M01, M19, M21, M22 |
| hide what it tried | every refusal is written to the ledger and emitted as an event, like a payment | z12, difftest |
| use an approval to get past a hard rule | approval lifts only caps and the payee hold, and re-checks a held swap's list and quote against the pool as it is then | M08, M18, M29 |
| order from another tab, or from a contract | only the tab's agent address orders; tabs are isolated | M15, M30, z2, z9 |
| shorten the payee hold | only the owner changes it, and a shorter hold never releases an address already waiting | M16, z16, z17 |

| A faulty or hostile router, pool or token | What the realm does | Pinned by |
|---|---|---|
| take more than the order | the router is approved for exactly the order, the approval is reset to 0, and both balances are measured: more out than the order, or less in than the minimum, reverts everything | `doSwap`, z13 (allowance 0) |
| a price that moves after the quote | the router enforces the minimum; a pool that can't fill it is refused and recorded (`quote-below-min-out`), not paid | M25 |

**In short.** A tab's funds leave only through `pay()` (a payment) or `doSwap()` (a swap). `pay()` creates its banker locally and never
keeps it, or moves a token tab's GRC20 through the registry as the realm itself. Every order passes
`spendpolicy.Check`, where every hard limit (frozen, expired, unknown payee, not enough balance, overflow) comes before any soft
one (caps, a new payee's hold), and an owner approval lifts only soft ones. Only the tab's agent may order and only its owner may
manage it. Retries with the same key never pay twice. Refusals are recorded on-chain like payments. A swap is checked as a payment to the router plus its own
rules (section 8). 18 unit tests, 4 property tests (16,000 random orders), 18 scenario filetests, a differential test of the whole
realm and a mutation run (38 of 38 broken rules caught) pin these rules.

## 1. The banker never leaves the paying function

The Gno standard library says it plainly (`chain/banker`):

> minting a banker is an IRREVOCABLE grant of spending authority over that address ... any access check your realm
> performs before spending (a frozen flag, an allowlist, a paused switch) is bypassed entirely by a retained banker.

So Bar Tab creates a `RealmSend` banker in exactly one place, `pay()`, as a local variable, sends, and returns. It is
never stored in a package variable, never returned, never passed to another realm. `grep -n NewBanker r/bartab/*.gno`
shows the single call. Every coin that leaves the realm goes through a `spendpolicy.Check` first; there is no other path.

## 2. Hard limits before soft limits

`spendpolicy.Check` runs in a fixed order, and every Deny comes before any Hold. An owner approval lifts a Hold
(over a cap, payee still in its hold period) and never a Deny (frozen, expired, unknown payee, not enough balance,
overflow). Approving an old hold re-checks it against the tab as it is now, so a hold to an address that has since been
removed or replaced is refused (filetest z1, step 7).

## 3. Payee address changes wait

Changing where a payee's money goes is the classic invoice-fraud move. A new payee, or a new address for an existing
name, is only usable without approval after the tab's hold period (filetest z1, steps 1 and 6).

## 4. Refusals are on the record

`Order` does not panic on a policy outcome. A refused or held order is written to the tab's ledger and emitted as a
`BarTab` event in the same transaction, so the owner sees what the agent tried, not only what it did. That includes an order
on a closed tab (since v3, filetest z12; the v1 and v2 realms answer it `deny:closed` without a ledger line).

## 5. Retries never pay twice

Agents retry. `Order` takes an `idemKey`; the same key on the same tab returns the first answer and moves nothing
(filetest z1, step 3).

## 6. Who may call what

- Only the tab's agent address can `Order` (z2). Only the owner can change payees, caps, holds, freeze or close (z3, z4).
- Funding (`OpenTab`, `TopUp`) accepts only a direct user call (`gnokey maketx call`), so the send envelope is the
  caller's own coins and not a balance an intermediate realm already held (the same guard as `r/demo/disperse`).
- When the order is signed by a session key, the session's own expiry is enforced and the session address is written to
  the ledger line.

## 7. Arithmetic

Daily totals use `math/overflow`; an order that would overflow is refused, not wrapped. Caps are validated on every
change (per-payment cap never above the daily cap, no negative values, unique payee names and addresses, at most 32).

## 8. Swaps (token tabs)

`SwapOrder` lets the agent buy a token on Gnoswap with the tab's token through one pool; `SwapRouteOrder` does the same
through up to 3 pools (e.g. GNS -> wugnot -> tUSD), running the router's multi-pool `ExactInSwapRoute`. A route must start
at the tab's token, chain each pool's output into the next and end at the token bought; only that last token must be on
the swap list, since the tokens in between never stay with the tab. Before anything moves:

- the token must be on the tab's swap list, set by the owner (`AllowSwap`), with the owner's slippage limit (1 to 1000 bps);
- the agent's `minOut` may not be lower than the router's own on-chain quote (`DrySwapRoute`, read in the same transaction)
  minus that limit, so a prompt-injected agent can't sell at a junk price; a `minOut` above the quote is refused too
  (`quote-below-min-out`) and recorded, instead of reverting at the router;
- the amount is checked by `spendpolicy.Check` exactly like a payment to the router's address, which must be a payee, so the
  per-order and daily caps, the new-payee hold, expiry and Freeze all apply. A held swap is re-checked (swap list and quote)
  when the owner approves it.

`doSwap()` approves the router proxy (`gno.land/r/gnoswap/router`) for exactly `amountIn`, calls it, resets the allowance to 0,
and measures both balances before and after: if more than `amountIn` left, or less than `minOut` arrived, it panics and the
whole order reverts. What was bought is sent to the **owner** in the same call; the agent's key never holds it. A plain `Order`
to the router's address is refused (`router-is-for-swaps`), since a transfer to it would just lose the tokens.

The router is trusted to do what its code says; the balance checks bound what a faulty one could take to the approved amount.

## Tests

`gno test ./p/spendpolicy` (18 unit tests, every branch and boundary, plus 4 property tests over 4,000 random orders each, plus a
differential test: 1,000 random spend sequences, 14,192 orders, whose expected decisions and tab state after every step come from a separate
Python reference written from the documented rules, `scripts/ref_spendpolicy.py`) and `gno test ./r/bartab` (18 filetests: the whole story, who may call what, freeze cancels holds, tabs are
isolated, at most 20 orders wait for the owner, the front page, a closed tab's refusals on the ledger, a wugnot tab's payments and
swaps through Gnoswap's router proxy with a test-only implementation behind it, a held swap approved and a stale one refused;
plus gas filetests `zg_*`). Worst-case gas for a runaway agent, before and after the
pending cap: [docs/GAS.md](docs/GAS.md).
`python3 scripts/mutate.py` breaks 38 of these rules one at a time; each one makes a test fail ([docs/MUTATION.md](docs/MUTATION.md)).
The realm-level differential test (`difftest/run.py`: 1,000 sequences, 27,094 calls against a separate Python model of the realm,
0 mismatches) also replays the same sequences against 7 planted bugs and must catch every one. CI runs all of it on every push.

## The MCP server (bartab-mcp)

`mcp/bartab_mcp.py` gives a model five tools (order, swap, quote, tab status, ledger) bound to one tab. It signs only with the agent key,
through gnokey with a password file (it never reads key material), and exposes no owner function, so a prompt-injected model
can at worst send orders the realm then pays, holds or refuses under the owner's rules. The tab id, realm and key come from
its environment, never from tool arguments; unknown arguments are refused; addresses, amounts and retry keys are checked and
the memo is filtered before any gnokey call (arguments go as an argv list, never through a shell); orders are rate-limited
(20 a minute by default); a JSON-RPC message over 1 MB is refused; a symlinked password file is refused.

## Not covered

- Swaps are exact-in, along one route (up to 3 pools) through Gnoswap's router; split routes are not offered.
- The owner web app (`app/`) signs through the Adena wallet; it never sees a key. It reads the tab with `TabInfo` (JSON).
- The owner key is trusted. Losing it loses the tab.
- Testnet only so far.
