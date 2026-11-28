# Bar Tab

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

Live on the Gno.land testnet (onyx-1): https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartab (the demo tab: https://onyx.testnets.gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartab:tab/1) · Demo video: https://apps.swiftbotlab.workers.dev/proof/bartab-demo.mp4

![Tab 1 on the testnet after the demo run (onyx-1)](docs/tab-1280.png)

## Why a realm

`p/jaekwon/allowancesender` gives a bounded spend capability and says outright that a destination allowlist and expiry
are "out of scope … wrap this further". Session keys limit *which realms* a key may call, not *how much* or *to whom*.
Bar Tab is that wrapper: amount, payee and time limits on a key you don't fully trust, with the owner one click away from
cutting it off. The gnoweb page is the whole app: balances, the spend bar, payees with hold times, Approve / Reject /
Freeze links, and the ledger.

## Packages

- `gno.land/p/<ns>/spendpolicy`: pure package, no state. `Check(policy, state, request) -> Allow | Hold | Deny` with a
  reason, `Record`, `Validate`. Any realm can import it to put limits on its own spending.
- `gno.land/r/<ns>/bartab`: the realm. `OpenTab`, `TopUp`, `SetPayee`, `RemovePayee`, `SetCaps`, `Order`, `Approve`,
  `Reject`, `Freeze`, `Unfreeze`, `CloseTab`, `Render`.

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

Or run the whole story: `scripts/demo.sh` (see the header for its variables). It opens a tab, adds two payees, and walks
through a held new payee, a paid order, a retry, a refused stranger, an order over the cap, a swapped payee address, two
approvals and a freeze, then prints the tab page.

## Tests

```sh
gno test ./p/spendpolicy   # 18 tests: every rule, every boundary
gno test ./r/bartab        # 7 filetests: the full story, plus who may call what
```

Each rule was also broken on purpose (frozen check, balance check, daily cap, payee-hold boundary, agent check,
idempotency, the approval re-check): every time, a test failed. Security notes: [SECURITY.md](SECURITY.md).

## Limits

ugnot only (GRC20 through wugnot is the next step). The owner key is trusted. Ledger pages show the newest 20 entries.

## Licence

MIT for this repository. Code published on Gno.land is also available under the Gno Network GPL (Network Interaction
Terms §5).

## Credits

Built on the Gno standard library and `p/moul/txlink` (action links), `p/nt/testutils` (tests). Design idea from the
`allowancesender` package notes.
