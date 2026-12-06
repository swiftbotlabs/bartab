# Security model

Bar Tab holds other people's coins and takes orders from a key the owner does not fully trust (an AI agent, a bot, a
session key). These are the rules the realm follows and the tests that pin them.

**In short.** Coins leave only through one function, which creates its banker locally and never keeps it. Every order passes
`spendpolicy.Check`, where every hard limit (frozen, expired, unknown payee, not enough balance, overflow) comes before any soft
one (caps, a new payee's hold), and an owner approval lifts only soft ones. Only the tab's agent may order and only its owner may
manage it. Retries with the same key never pay twice. Refusals are recorded on-chain like payments. 18 unit tests, 4 property tests
(16,000 random orders), 12 scenario filetests, a differential test of the whole realm and a mutation run (22 of 22 broken rules
caught) pin these rules.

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

## Tests

`gno test ./p/spendpolicy` (18 unit tests, every branch and boundary, plus 4 property tests over 4,000 random orders each, plus a
differential test: 1,000 random spend sequences, 14,192 orders, whose expected decisions and tab state after every step come from a separate
Python reference written from the documented rules, `scripts/ref_spendpolicy.py`) and `gno test ./r/bartab` (12 filetests: the whole story, who may call what, freeze cancels holds, tabs are
isolated, at most 20 orders wait for the owner, the front page, a closed tab's refusals on the ledger; plus gas filetests `zg_*`). Worst-case gas for a runaway agent, before and after the
pending cap: [docs/GAS.md](docs/GAS.md).
`python3 scripts/mutate.py` breaks 22 of these rules one at a time; each one makes a test fail ([docs/MUTATION.md](docs/MUTATION.md)).
The realm-level differential test (`difftest/run.py`: 1,000 sequences, 27,094 calls against a separate Python model of the realm,
0 mismatches) also replays the same sequences against 7 planted bugs and must catch every one. CI runs all of it on every push.

## The MCP server (bartab-mcp)

`mcp/bartab_mcp.py` gives a model three tools (order, tab status, ledger) bound to one tab. It signs only with the agent key,
through gnokey with a password file (it never reads key material), and exposes no owner function, so a prompt-injected model
can at worst send orders the realm then pays, holds or refuses under the owner's rules. The tab id, realm and key come from
its environment, never from tool arguments; unknown arguments are refused; addresses, amounts and retry keys are checked and
the memo is filtered before any gnokey call (arguments go as an argv list, never through a shell); orders are rate-limited
(20 a minute by default); a JSON-RPC message over 1 MB is refused; a symlinked password file is refused.

## Not covered

- Only ugnot. GRC20 tokens (through wugnot or grc20 tellers) are a planned extension.
- The owner key is trusted. Losing it loses the tab.
- Testnet only so far.
