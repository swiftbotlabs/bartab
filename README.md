# Bar Tab

[![ci](https://github.com/swiftbotlabs/bartab/actions/workflows/ci.yml/badge.svg)](https://github.com/swiftbotlabs/bartab/actions/workflows/ci.yml)

**Give your AI agent a tab, not your wallet.**

Bar Tab is a Gno realm that holds the coins and lets an agent's key spend them only within the rules you set. You open a
tab, name the agent's address and add the payees. The agent orders payments. Before a coin moves, the realm checks
every order and pays it, holds it for you, or refuses it, and writes the decision to an on-chain ledger you can read in
gnoweb.

| Rule | What happens |
|---|---|
| Per-payment cap | A bigger order waits for your approval |
| Daily cap (UTC day, block time) | Orders past the cap wait for your approval |
| Payee allowlist | Any other address is refused |
| Payee address hold | A new payee, or a new address for an existing one, waits out a hold period first: the classic invoice-fraud move |
| Expiry | The tab's own expiry, and the session key's expiry when the order is signed with one |
| Freeze | One call: every later order is refused and pending ones are cancelled |
| Retries | The same idempotency key never pays twice |

An approval lifts the soft limits (caps, payee hold) and never the hard ones (frozen, expired, not a payee, not enough
on the tab). Approving an old hold re-checks it against the tab as it is now, so a hold to an address you have since
replaced is refused.

## 60-second judge quickstart

1. **See it decide, live** (no install): the realm on onyx-1, https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3 .
   The front page shows the newest tab's last decisions: paid, held for the owner, refused.
2. **A real AI agent's run**: tab 2, https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3:tab/2 .
   Its ledger lists every decision on the agent's orders, with the reason.
3. **The checks behind it**, with gno v1.8.0: `gno test ./p/spendpolicy && gno test ./r/bartab` (unit, property, differential
   and gas tests; CI runs the same on every push).
4. **Plug in an agent**: `python3 mcp/bartab_mcp.py` is an MCP server with three tools (order, tab status, ledger) and no owner
   powers; setup under [A real AI agent on the tab](#a-real-ai-agent-on-the-tab).

How to read the counters: "Spent today" counts the current UTC day only (the daily cap resets at 00:00 UTC), so a tab whose
payments were on an earlier day shows 0 here while its ledger still lists them. "Orders held" are waiting for the owner;
"orders cut off" were refused and moved no coins.

**Try it live** on the Gno.land testnet (onyx-1), the current code: https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3 . The front page opens on the newest tab's last decisions, paid, held and refused; tab 2 is a real AI agent's run (https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3:tab/2) · Demo video: https://youtu.be/aEBGDdqq-tA

> Realms on gno.land can't be upgraded in place, so each version lives at its own path. **v3** (`bartabv3`, with `p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv3` and `r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv3`, deployed with `SUFFIX=v3 scripts/deploy.sh`) is the current code. v1 and v2 are archived: see [Archive](#archive).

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
  `Reject`, `Freeze`, `Unfreeze`, `CloseTab`, `Render`.
- `gno.land/r/<ns>/pocket`: a second, independent realm that imports `p/spendpolicy`, **live on the testnet** as
  [`pocketv3`](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv3) (its source imports
  `gno.land/p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv3`; see [Pocket money](#pocket-money-a-second-realm-on-the-same-package)).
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

**Open a tab from the browser.** gnoweb pre-fills a function's form from its link, coins included. This link opens the
`OpenTab` form of the live v3 realm with 1 GNOT per payment, 2.5 GNOT a day, a 1 h payee hold, no expiry and 10 GNOT to
send; type the agent's address (edit any field) and sign the command gnoweb shows:

https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3$help&func=OpenTab&perPayment=1000000&dailyCap=2500000&payeeHoldSecs=3600&expiresUnix=0&.send=10000000ugnot

Or run the whole story: `scripts/demo.sh` (see the header for its variables). It opens a tab, adds two payees, and walks
through a held new payee, a paid order, a retry, a refused stranger, an order over the cap, a swapped payee address, two
approvals and a freeze, then prints the tab page.

## Tests

Every push runs all of this in CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) with gno built from the tagged
v1.8.0 release source (v1.7.1 too, for the plain tests and a 100-sequence differential run), so the numbers below are
re-measured on each push, not just claimed.

```sh
gno test ./p/spendpolicy   # 18 unit tests, 4 property tests (4,000 random orders each),
                           #   package differential test: 1,000 sequences, 14,192 orders vs scripts/ref_spendpolicy.py
gno test ./r/bartab        # 12 scenario filetests, 1 realm differential chunk (100 sequences, 2,702 calls), 11 gas filetests
gno test ./r/pocket        # 1 filetest: a second realm on the same policy
python3 difftest/run.py    # realm differential test: 1,000 sequences, 27,094 calls, 7 planted bugs (see below)
python3 scripts/mutate.py  # mutation run: breaks 22 rules one at a time; every one must make a test fail
python3 -m unittest mcp/test_bartab_mcp.py   # bartab-mcp offline tests (protocol, input checks)
```

The property tests check, for any policy, balance and order: an Allow never pays from a frozen or expired tab, more than the
balance, or a non-payee, and never passes a soft limit without approval; an approval never lifts a Deny; `Record` keeps the
balance and the day's total right; `Check` never panics.

The mutation run ([docs/MUTATION.md](docs/MUTATION.md)) breaks one rule at a time in a scratch copy: **22 of 22 broken rules
make a test fail**, and CI fails if the committed report differs from what it measures. Its first run found a gap: nothing
tested that Freeze cancels pending holds (a cancelled hold could be approved after Unfreeze). That test now exists
(`z8_freeze_cancels_holds`). Security notes: [SECURITY.md](SECURITY.md).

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
| Clean realm (v3 code, 6 Dec): 1,000 sequences, 27,094 calls (answers: 1,354 allow, 1,646 hold, 7,488 deny, 6,953 rejected calls such as a stranger's Freeze, 9,653 ok or a new tab id) | **0 mismatches** |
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
agent exactly three tools, all bound to one tab:

| Tool | Does |
|---|---|
| `bartab_order(to, amount_ugnot, memo, retry_key)` | sends a real `Order` tx with the agent key; answers `PAID`, `HELD` (waits for the owner) or `REFUSED`, with the tx hash |
| `bartab_tab_status()` | status, balance, spent today, caps, payees (and which are on hold), orders waiting for the owner |
| `bartab_ledger(limit)` | the tab's on-chain ledger, newest first, refusals included |

It holds only the agent key (through gnokey; it never reads key material) and has no owner tools: no Approve, Freeze or
SetPayee, so the agent can't talk its way past the limits. The tab, realm and key come from its config, not from the model.
It checks every argument before gnokey runs and rate-limits orders (20 a minute by default).

```sh
# Claude Code (any MCP client works the same way: a command plus env)
claude mcp add bartab \
  -e BARTAB_PKG=gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv3 -e BARTAB_TAB=<your tab> \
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
three tools and calls them. Not yet run against the testnet realm.

Already using [gnomcp](https://mcp.gno.dev/)? Its `gno_call` can call `Order` within a session's budget; bartab-mcp is the
narrower option, an agent that can do nothing but order from its tab.

## Pocket money: a second realm on the same package

`r/pocket` is an independent realm that imports `p/spendpolicy`: an owner funds several spenders (bots or people), each with
its own per-payment and daily limits, paying from the owner's shop list. No queue: an order the policy would hold is answered
"ask the owner". It shows the policy is reusable as-is, and it is deployed: **live on the testnet at
https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv3**. Its source
([pocket.gno](https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/pocketv3$source&file=pocket.gno)) imports
`gno.land/p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv3` (deployed 6 Dec, block 1661305, by `SUFFIX=v3 scripts/deploy.sh`).
Any realm can do the same: `import sp "gno.land/p/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/spendpolicyv3"`, keep an `sp.Policy` and an
`sp.State`, call `sp.Check` before you pay and `sp.Record` after.

## Limits

ugnot only (GRC20 through wugnot is the next step). The owner key is trusted. Ledger pages show the newest 20 entries.

## Archive

Superseded, not maintained, kept live only for the record (realms can't be deleted). Use v3.

| Version | Realm | Deployed | Why superseded |
|---|---|---|---|
| v2 | https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv2 | 3 Dec | an order on a closed tab is refused but not written to the ledger |
| v1 | https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartab | 26 Nov | the same, and it predates the 20-order cap in [docs/GAS.md](docs/GAS.md) |

## Licence

MIT for this repository. Code published on Gno.land is also available under the Gno Network GPL (Network Interaction
Terms §5).

## Credits

Built on the Gno standard library and `p/moul/txlink` (action links), `p/nt/testutils` (tests). Design idea from the
`allowancesender` package notes.
