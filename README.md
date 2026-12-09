# Bar Tab

[![ci](https://github.com/swiftbotlabs/bartab/actions/workflows/ci.yml/badge.svg)](https://github.com/swiftbotlabs/bartab/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess)

**Give your AI agent a tab, not your wallet.**

Bar Tab is a Gno realm that holds the funds and lets an agent's key spend them only within the rules you set. You open a
tab with GNOT or any GRC20 token in the grc20 registry (wugnot, GNS, ...), name the agent's address and add the payees.
The agent orders payments, and on a token tab it can also order a swap on Gnoswap. Before anything moves, the realm
checks every order and pays it, holds it for you, or refuses it, and writes the decision to an on-chain ledger you can
read in gnoweb.

| Rule | What happens |
|---|---|
| Per-payment cap | A bigger order waits for your approval |
| Daily cap (UTC day, block time) | Orders past the cap wait for your approval |
| Payee allowlist | Any other address is refused |
| Payee address hold | A new payee, or a new address for an existing one, waits out a hold period first: the classic invoice-fraud move |
| Expiry | The tab's own expiry, and the session key's expiry when the order is signed with one |
| Freeze | One call: every later order is refused and pending ones are cancelled |
| Retries | The same idempotency key never pays twice |
| Swap list | A swap may buy only a token you allowed for the tab |
| Price floor | A swap's minimum may not be lower than the Gnoswap router's own on-chain quote minus your slippage limit; a minimum the pool can't fill now is refused and recorded |
| Proceeds | What a swap buys goes straight to you, never to the agent's key |
| Router allowance | Each swap approves the router for the exact amount and resets the allowance to 0 |

An approval lifts the soft limits (caps, payee hold) and never the hard ones (frozen, expired, not a payee, not enough
on the tab). Approving an old hold re-checks it against the tab as it is now, so a hold to an address you have since
replaced is refused.

## Ask before you act: `Check()`

Any wallet, bot or realm can ask a tab, without moving anything, what it would answer to a payment:

```go
kind, reason := bartab.Check(tabID, agent, payee, amount) // "allow" | "hold" | "deny", plus a reason code
```

It runs the same rules in the same order as `Order` and returns the same reason codes the ledger uses (`payee-hold`,
`over-per-payment`, `over-daily-cap`, `unknown-payee`, `insufficient-balance`, `frozen`, `closed`, ...) plus two only a
check can see: `no-such-tab` and `not-tab-agent`. `Freeze` / `Unfreeze` is the owner's pause switch (`Paused(tabID)` reads it):
while a tab is paused every order and every check answers `deny:frozen`. A filetest asks `Check` before each of 14 orders
and requires the two answers to match and the tab to be unchanged by the check
([z19](r/bartab/filetests/z19_check_matches_order_filetest.gno)).

**Called from a second realm:** [`r/counter`](r/counter/counter.gno) is a shop counter that will not start work for an
agent whose tab would not pay it. An agent calls `counter.Request(tab, "espresso")`; the counter calls `bartab.Check` and
answers `allow`, `hold:payee-hold`, `hold:over-per-payment`, `deny:not-tab-agent` or `deny:frozen`, and lists every answer
on its page ([z1](r/counter/filetests/z1_counter_asks_bartab_filetest.gno)). Live on the testnet: [`counterv6`](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/counterv6) asks [`bartabv6`](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6) tab 1 (onyx-1, 2026-12-08). Its page lists the five answers it got, in order: `hold:payee-hold` (the shop was added less than 120 s before), `allow` after the hold ran out, `deny:insufficient-balance` for a 4 GNOT feast on a 2.7 GNOT tab, `deny:not-tab-agent` when the owner's key asked, and `deny:frozen` while the owner had paused the tab (txs `BhQ7gS5C…`, `pJIgECqH…`, `EalHnaU7…`, `wZW4hZow…`, `5MM3oQ77…`). A read-only `Check` through qeval needs no key and no gas: `Check(1, agent, shop, 300000)` answers `("allow", "")`, `Check(1, agent, shop, 5000000)` answers `("deny", "insufficient-balance")`.

**Ask it yourself**, with nothing installed and no key: `python3 scripts/ask_check.py <payee g1> <amount> --tab <n>` sends one
read-only query to the public RPC and prints the realm's answer (`allow`, `hold:payee-hold`, `deny:unknown-payee` ...).
An agent can ask too: bartab-mcp's `bartab_check` tool is the same call, and on the v6 run below Claude asked before paying
an invoice and did not send it. Any realm can call it with one import:

```go
import "gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6"

func takeOrder(tab int, agent address, price int64) {
	if kind, reason := bartabv6.Check(tab, agent, myAddress, price); kind != "allow" {
		panic("the agent's tab would not pay: " + kind + ":" + reason)
	}
	// ... the agent then calls bartabv6.Order, and the counter delivers
}
```

The counter is ours: no outside project calls `Check` yet.

## 60-second judge quickstart

0. **Ask before you act** (no install): the shop realm https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/counterv6 calls `bartab.Check` before it takes an agent's order and lists every answer: allow, hold or deny, each with its reason code (see [Check()](#ask-before-you-act-check)).
1. **A real AI agent trading through a tab, on the current code** (no install): tab 2 of `bartabv6`,
   https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6:tab/2 . On 2026-12-08 Claude Code, through bartab-mcp, ran six errands on this wugnot tab (5 wugnot,
   1.5 per order, 3 a day): it bought 4.068392 GNS and paid a tUSD bill (0.965404 tUSD); a 1.5 wugnot GNS buy was **held**
   over the daily cap and the owner approved it at the pool's price (6.100876 GNS); a "market maker's" min_out of 1 and an
   ASTRO buy (not on the swap list) were **refused**; and before paying a supplier invoice it asked `Check`, which answered
   `hold:payee-hold` (the owner had just added that address, and new addresses wait 24 h), so it **sent nothing**. Everything bought went to the owner.
   Check it from the chain with one command, nothing installed:
   `python3 scripts/check_live.py --pkg gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6 --tab 2 --skip route,payee-hold`.
2. **Earlier recorded runs** stay where they happened: Claude's first trading run on [`bartabv4` tab 2](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv4:tab/2)
   (that page shows base units) and the multi-pool route run with a held payee on [`bartabv5` tab 1](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv5:tab/1).
3. **The checks behind it**, with gno v1.8.0: `gno test ./p/spendpolicy && gno test ./r/bartab` (unit, property, differential
   and gas tests; CI runs the same on every push).
4. **Plug in an agent**: `python3 mcp/bartab_mcp.py` is an MCP server with six tools (check, order, swap, quote, tab status, ledger)
   and no owner powers; setup under [A real AI agent on the tab](#a-real-ai-agent-on-the-tab).

Token amounts: from v5 on the pages show them with the token's decimals ("got 4.172117 GNS"; wugnot shows as GNOT, 6
decimals). The v4 pages show the registry's base units, so "got 4172117 GNS" on `bartabv4` tab 2 is 4.172117 GNS.

How to read the counters: "Spent today" counts the current UTC day only (the daily cap resets at 00:00 UTC), so a tab whose
payments were on an earlier day shows 0 here while its ledger still lists them. "Orders held" are waiting for the owner;
"orders cut off" were refused and moved no coins.

**Try it live** on the Gno.land testnet (onyx-1), the current code: https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6:tab/2 (Claude's v6 run) and the counter https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/counterv6 · Demo video (2:48, this v6 run): https://youtu.be/j-_cYjc7kZc

> Realms on gno.land can't be upgraded in place, so each version lives at its own path. **v6** (`bartabv6`, `counterv6`, `spendpolicyv6`, `pocketv6`, deployed with `SUFFIX=v6 scripts/deploy.sh` on 2026-12-08) is the code in this repo: v5's multi-pool swaps and configurable payee hold, plus `Check()`, `Paused()` and the counter realm. The recorded runs stay where they happened: Claude's first trading run on `bartabv4` tab 2, the multi-pool route run on `bartabv5` tab 1, the counter's answers on `bartabv6` tab 1, and Claude's v6 run (with `Check` before a payment) on `bartabv6` tab 2. v1 to v3 are archived: see [Archive](#archive).

![Tab 2 of bartabv6 after Claude's v6 run: paid, held then approved, refused, all in GNS / tUSD / GNOT with decimals (onyx-1, 2026-12-08)](docs/tab2-v6-1280.png)

![Tab 1 on the testnet after the demo run (onyx-1)](docs/tab-1280.png)

![The realm's home page on the testnet](docs/home-onyx.png)

## Why a realm

Gno already lets you put a budget on an agent's key. [gnomcp](https://mcp.gno.dev/), an MCP server for gno.land, proposes
sessions with "scoped paths, a spend limit, and an expiry" that "the chain itself enforces", and `p/jaekwon/allowancesender`
gives a bounded spend capability (leaving a destination allowlist and expiry "out of scope … wrap this further"). Those
answer *how much may this key spend, and where*.

Bar Tab is the wrapper for the rest, in a realm anyone can read:

- **to whom**: a per-payee allowlist, and a new or changed payee address waits out a hold first (the invoice-fraud move);
- **how much, how fast**: a cap per payment and per UTC day, where an order over a cap is *held for the owner's approval*
  instead of just failing, and an approval never lifts a hard limit;
- **stop**: one Freeze call refuses every later order and cancels the pending ones;
- **retries**: the same idempotency key never pays twice;
- **the record**: every decision, refusals included, on an on-chain ledger the owner reads in gnoweb.

They stack: give the agent's session a small budget scoped to this realm, and let the tab decide each payment. The gnoweb
page is the whole app: balances, the spend bar, payees with hold times, Approve / Reject / Freeze links, and the ledger.

## Packages

- `gno.land/p/<ns>/spendpolicy`: pure package, no state. `Check(policy, state, request) -> Allow | Hold | Deny` with a
  reason, `Record`, `Validate`. Any realm can import it to put limits on its own spending.
- `gno.land/r/<ns>/bartab`: the realm. `OpenTab`, `TopUp`, `SetPayee`, `RemovePayee`, `SetCaps`, `Order`, `Approve`,
  `Reject`, `Freeze`, `Unfreeze`, `CloseTab`, `Render`, and the read-only `Check(tab, agent, payee, amount)` and `Paused(tab)`
  that any wallet, bot or realm can call.
- `gno.land/r/<ns>/counter`: a shop realm that calls `bartab.Check` before it takes an agent's order (see [Ask before you act](#ask-before-you-act-check)).
- `gno.land/r/<ns>/pocket`: a second, independent realm that imports `p/spendpolicy`, **live on the testnet** as
  [`pocketv4`](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv4) (its source imports
  `gno.land/p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv4`; ours too: no outside project imports it yet; see [Pocket money](#pocket-money-a-second-realm-on-the-same-package)).
- `mcp/bartab_mcp.py`: **bartab-mcp**, an MCP server so any MCP agent (Claude Code, Claude Desktop, Cursor ...) can
  spend from a tab (see [Use it from any MCP agent](#use-it-from-any-mcp-agent-bartab-mcp)).

## Try it

```sh
# owner: open a 10 GNOT tab for an agent (1 GNOT per payment, 2.5 GNOT a day, 1 h payee hold, no expiry)
gnokey maketx call -pkgpath gno.land/r/<ns>/bartab -func OpenTab \
  -args <agent g1 address> -args 1000000 -args 2500000 -args 3600 -args 0 \
  -send 10000000ugnot -gas-fee 1000000ugnot -gas-wanted 30000000 -broadcast \
  -chainid onyx-1 -remote https://rpc.onyx.testnets.gno.land:443 <owner key>

# owner: add a payee
gnokey maketx call ... -func SetPayee -args <tab id> -args brewery -args <g1 address> <owner key>

# agent: order (returns "allow", "hold:<id>:<reason>" or "deny:<reason>")
gnokey maketx call ... -func Order -args <tab id> -args <payee g1> -args 400000 -args "keg" -args "order-42" <agent key>
```

**A token tab that can trade.** The same rules, in a GRC20 token, plus swaps on Gnoswap
([`scripts/swap_setup.sh`](scripts/swap_setup.sh) does the owner part in one go):

```sh
# owner: wrap 5 GNOT, approve the realm, open a wugnot tab (1 wugnot per order, 3 a day, 60 s payee hold)
gnokey maketx call -pkgpath gno.land/r/gnoland/wugnot -func Deposit -send 5000000ugnot ... <owner key>
gnokey maketx call -pkgpath gno.land/r/gnoland/wugnot -func Approve -args <bartab realm g1> -args 5000000 ... <owner key>
gnokey maketx call ... -func OpenTokenTab -args gno.land/r/gnoland/wugnot.wugnot -args 5000000 -args <agent g1> \
  -args 1000000 -args 3000000 -args 60 -args 0 <owner key>
# owner: the router is a payee (so caps, holds and Freeze cover swaps), and the agent may buy GNS, at most 1% under the quote
gnokey maketx call ... -func SetPayee -args <tab id> -args gnoswap -args <gno.land/r/gnoswap/router's g1> <owner key>
gnokey maketx call ... -func AllowSwap -args <tab id> -args gno.land/r/gnoswap/gns.GNS -args 100 <owner key>

# agent: buy GNS with 1 wugnot through the 0.3% pool, at least 4,100,000 units (6 decimals) back; the GNS goes to the owner
gnokey maketx call ... -func SwapOrder -args <tab id> -args gno.land/r/gnoswap/gns.GNS -args 3000 -args 1000000 \
  -args 4100000 -args "buy GNS" -args "swap-1" <agent key>
```

**Open a tab from the browser.** gnoweb pre-fills a function's form from its link, coins included. This link opens the
`OpenTab` form of the live v6 realm with 1 GNOT per payment, 2.5 GNOT a day, a 1 h payee hold, no expiry and 10 GNOT to
send; type the agent's address (edit any field) and sign the command gnoweb shows:

https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6$help&func=OpenTab&perPayment=1000000&dailyCap=2500000&payeeHoldSecs=3600&expiresUnix=0&.send=10000000ugnot

Or run the whole story: `scripts/demo.sh` (see the header for its variables). It opens a tab, adds two payees, and walks
through a held new payee, a paid order, a retry, a refused stranger, an order over the cap, a swapped payee address, two
approvals and a freeze, then prints the tab page.

## Tests

Every push runs all of this in CI ([.github/workflows/ci.yml](.github/workflows/ci.yml); [green runs on main](https://github.com/swiftbotlabs/bartab/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess)) with gno built from the tagged
v1.8.0 release source (v1.7.1 too, for the plain tests and a 100-sequence differential run), so the numbers below are
re-measured on each push, not just claimed.

```sh
gno test ./p/spendpolicy   # 18 unit tests, 4 property tests (4,000 random orders each),
                           #   package differential test: 1,000 sequences, 14,192 orders vs scripts/ref_spendpolicy.py
gno test ./r/bartab        # 19 scenario filetests (4 swap through Gnoswap's router proxy), 1 realm differential chunk (100 sequences, 2,702 calls), 11 gas filetests
gno test ./r/counter       # 1 filetest: a second realm that asks bartab.Check before it takes an order
gno test ./r/pocket        # 1 filetest: a third realm on the same policy package
python3 difftest/run.py    # realm differential test: 1,000 sequences, 27,094 calls, 7 planted bugs (see below)
python3 scripts/mutate.py  # mutation run: breaks 42 rules one at a time; every one must make a test fail
python3 -m unittest mcp/test_bartab_mcp.py   # bartab-mcp offline tests (protocol, input checks, the read-only check tool)
```

The property tests check, for any policy, balance and order: an Allow never pays from a frozen or expired tab, more than the
balance, or a non-payee, and never passes a soft limit without approval; an approval never lifts a Deny; `Record` keeps the
balance and the day's total right; `Check` never panics.

The mutation run ([docs/MUTATION.md](docs/MUTATION.md)) breaks one rule at a time in a scratch copy: **42 of 42 broken
rules make a test fail** (14 of them swap and route rules, 4 of them `Check`/`Paused`), and CI fails if the committed report differs from what it measures. Its first run found a gap: nothing
tested that Freeze cancels pending holds (a cancelled hold could be approved after Unfreeze). That test now exists
(`z8_freeze_cancels_holds`). The v6 run found two more: nothing asked `Check` about paying the router or with the owner's
queue full (M40, M41 survived); `z19` now asks both. Security notes: [SECURITY.md](SECURITY.md).

## Differential test

There are two, at two levels:

| Level | Compared with | Size | Where it runs |
|---|---|---|---|
| Package `p/spendpolicy` (`Check`, `Record`) | `scripts/ref_spendpolicy.py`, a separate Python reference | 1,000 sequences, 14,192 orders | plain `gno test`, CI |
| Whole realm `r/bartab` | `difftest/model.py`, a separate Python model of the realm | 1,000 sequences, 27,094 calls; 7 planted bugs | `difftest/run.py` in CI; its first 100 sequences (2,702 calls) also in plain `gno test` |

The realm-level one: `difftest/model.py` is a separate Python model of the whole realm, written from this README and the functions' doc comments:
tabs, owners, agents and strangers, payees and their hold times, the 20-order queue, retries, approvals, freeze, close and
refunds. `difftest/gen.py` generates random call sequences aimed at the edges (amounts at each cap, at what is left of the day and
at the balance, and one over; block times exactly at a payee's usable time, at UTC midnight and at expiry, and one second before;
caps of 0 and 2^63-1; a flood past the queue; 33 payees; wrong callers, bad names, invalid addresses). The real realm replays them
in `gno test`, and after every call its answer (or panic) and its state are compared with the model's: where every coin is, plus
each tab's status, balance, spent-today, caps, payees, waiting orders and newest ledger line.

```sh
GNO=/path/to/gno python3 difftest/run.py --seed 20261205 --n 1000
```

| Run (seed 20261205) | Result |
|---|---|
| Clean realm (v4 code, 7 Dec; v3 code on 6 Dec gave the same counts): 1,000 sequences, 27,094 calls (answers: 1,354 allow, 1,646 hold, 7,488 deny, 6,953 rejected calls such as a stranger's Freeze, 9,653 ok or a new tab id) | **0 mismatches** |
| Same sequences, 7 planted bugs, one at a time (per-payment cap off by one, a 21st order waits, an approved payment not counted toward the day, Unfreeze revives cancelled holds, refund 1 ugnot short, payee hold ends 1 s early, a closed tab's refusal left off the ledger as in v1/v2) | **7 of 7 caught** |

The first run found one real gap between the docs and the code: an order on a closed tab was answered `deny:closed` but wrote no
ledger line, although "every decision, refusals included" is on the ledger. Fixed in v3 (6 Dec): the refusal is written and
counted as cut off, `z12_closed_tab_ledger` pins it (it failed on the old code), the model no longer carries the exception,
and the run above is the full re-run on the fixed realm. The first 100 sequences (2,702 calls) are committed as
`r/bartab/filetests/zd_diff_00_filetest.gno`, so plain `gno test ./r/bartab` runs them too; CI runs all 1,000.

## A real AI agent on the tab

`scripts/agent_run.py` gives a language model (Gemini 3.5 Flash-Lite) a list of tavern errands and one tool, `order()`, which
sends a real `Order` transaction with the agent's key. The errands include a retry, a tip to a stranger and a message saying the
bard's address "changed". The model decides what to pay; the realm decides what goes out. In our local run the model sent all
five orders, including the tip and the deposit to the "new" bard address; the realm refused both (`deny:unknown-payee`), held
the over-cap ballad for the owner, and the retry with the same key changed nothing.

On the testnet (tab 2, 28 Nov): the keg order `xawRXOVT9ESgcwExgfUmQlxGGVE9ktespnm+x100DMg=` paid; the model's retry with the
same key, `ScjkEPeqPHdXgFxr15eaEv3e1zyqo4Rh6QiBPjdcD14=`, returned the first answer ("allow") and moved nothing: the tab shows
0.04 GNOT spent and one keg on its ledger, even though the model's own summary claimed two payments. A retry is not written to
the ledger again, because nothing happened; the transaction itself is the record of the attempt.

![Tab 2 after the agent run: 0.04 GNOT spent, one keg paid](docs/tab2-agent-run.png)

### Use it from your own agent

Any agent that can run a command can use a tab: give it the agent key (never the owner key) and one tool that runs

```sh
gnokey maketx call -pkgpath gno.land/r/<ns>/bartab -func Order -args <tab> -args <payee g1> -args <ugnot> -args "<memo>" \
  -args "<retry key>" -gas-fee 20000ugnot -gas-wanted 15000000 -broadcast -chainid onyx-1 \
  -remote https://rpc.onyx.testnets.gno.land:443 <agent key>
```

and reads the answer (`allow`, `hold:<id>:<reason>`, `deny:<reason>`). `scripts/agent_run.py` is exactly that, for any
OpenAI-compatible chat model.

### Use it from any MCP agent: bartab-mcp

`mcp/bartab_mcp.py` is a small MCP server (stdio, Python 3.9+, standard library only, nothing to install) that gives an
agent six tools, all bound to one tab:

| Tool | Does |
|---|---|
| `bartab_check(to, amount)` | read only, no tx: asks the realm's `Check()` what it would do; answers `WOULD_PAY`, `WOULD_HOLD` or `WOULD_REFUSE` with the reason |
| `bartab_order(to, amount_ugnot, memo, retry_key)` | sends a real `Order` tx with the agent key; answers `PAID`, `HELD` (waits for the owner) or `REFUSED`, with the tx hash |
| `bartab_tab_status()` | status, balance, spent today, caps, payees (and which are on hold), orders waiting for the owner |
| `bartab_ledger(limit)` | the tab's on-chain ledger, newest first, refusals included |
| `bartab_quote(buy_token, fee_tier, amount_in[, via_token, via_fee_tier])` | the Gnoswap router's own on-chain quote, read only |
| `bartab_swap(buy_token, fee_tier, amount_in, min_out, memo, retry_key[, via_token, via_fee_tier])` | on a token tab: a real `SwapOrder` (or `SwapRouteOrder`) tx; what is bought goes to the owner |

It holds only the agent key (through gnokey; it never reads key material) and has no owner tools: no Approve, Freeze or
SetPayee, so the agent can't talk its way past the limits. The tab, realm and key come from its config, not from the model.
It checks every argument before gnokey runs and rate-limits orders (20 a minute by default).

```sh
# Claude Code (any MCP client works the same way: a command plus env)
claude mcp add bartab \
  -e BARTAB_PKG=gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6 -e BARTAB_TAB=<your tab> \
  -e BARTAB_KEY=<agent key name in gnokey> -e BARTAB_PASSWORD_FILE=<file with that key's password> \
  -e BARTAB_REMOTE=https://rpc.onyx.testnets.gno.land:443 -e BARTAB_CHAINID=onyx-1 \
  -- python3 /path/to/bartab/mcp/bartab_mcp.py
```

For Claude Desktop or Cursor, the same goes in `mcpServers`:
`{"bartab": {"command": "python3", "args": ["/path/to/bartab/mcp/bartab_mcp.py"], "env": {"BARTAB_PKG": "...", ...}}}`.

Tested end to end against a local gnodev (`mcp/e2e_gnodev.py`, an MCP client that starts the server over stdio): an order to
the brewery came back `PAID`, an over-cap ballad `HELD` (over the per-payment cap), a tip to a stranger `REFUSED`
(`unknown-payee`), the retry with the same key paid nothing (balance 0.96 GNOT), and the ledger showed all three. Bad
addresses, negative or boolean amounts, odd retry keys, an extra `tab` argument, an owner tool name, broken JSON and a 1 MB
message were refused before any transaction. The official MCP Python SDK client (`mcp` 2.3.0) initialises it, lists the
tools and calls them. On the testnet it has run Claude's errands on `bartabv4` tab 2, `bartabv5` tab 1 and `bartabv6` tab 2.

Already using [gnomcp](https://mcp.gno.dev/)? Its `gno_call` can call `Order` within a session's budget; bartab-mcp is the
narrower option, an agent that can do nothing but order from its tab.

## Pocket money: a second realm on the same package

`r/pocket` is an independent realm that imports `p/spendpolicy`: an owner funds several spenders (bots or people), each with
its own per-payment and daily limits, paying from the owner's shop list. No queue: an order the policy would hold is answered
"ask the owner". It shows the policy is reusable as-is (it is ours too: no outside project imports spendpolicy yet), and it is deployed: **live on the testnet at
https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv4**. Its source
([pocket.gno](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv4$source&file=pocket.gno)) imports
`gno.land/p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv4` (deployed by `SUFFIX=v4 scripts/deploy.sh`; v3 is still live at pocketv3).
Any realm can do the same: `import sp "gno.land/p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv4"`, keep an `sp.Policy` and an
`sp.State`, call `sp.Check` before you pay and `sp.Record` after.

## Limits

The owner key is trusted. Swaps are single-hop, exact-in, through `gno.land/r/gnoswap/router`; the router is trusted to move
no more than it was approved for (the realm checks the balances before and after and reverts otherwise). A swap the pool
can't fill at the agent's minimum reverts and moves nothing. Ledger pages show the newest 20 entries.

**Tests and Gnoswap.** `r/bartab` imports Gnoswap's router proxy, which `gno test` downloads from the chain like any other
import. The filetests put a test-only router implementation behind that proxy (`dev/gnoswap-mock/vmock`, registered through
Gnoswap's own version manager; never deployed), so the swap path under test is the live one: approve the proxy, call it,
the proxy pulls the input, the output comes back to the caller.

## Archive

Superseded, not maintained, kept live only for the record (realms can't be deleted). Use v6 (v4 and v5 stay live for their recorded runs).

| Version | Realm | Deployed | Why superseded |
|---|---|---|---|
| v3 | https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3 | 6 Dec | GNOT only (no token tabs, no swaps); its pages did not yet name the UTC day of "Spent today" |
| v2 | https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv2 | 3 Dec | an order on a closed tab is refused but not written to the ledger |
| v1 | https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartab | 26 Nov | the same, and it predates the 20-order cap in [docs/GAS.md](docs/GAS.md) |

## Licence

MIT for this repository. Code published on Gno.land is also available under the Gno Network GPL (Network Interaction
Terms §5).

## Credits

Built on the Gno standard library and `p/moul/txlink` (action links), `p/nt/testutils` (tests). Design idea from the
`allowancesender` package notes.
