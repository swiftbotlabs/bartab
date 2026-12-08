#!/usr/bin/env python3
"""Ask a live Bar Tab what it WOULD do with a payment, from anywhere: read only, no keys, no gas, nothing installed (Python 3.9+).

  python3 scripts/ask_check.py <payee g1...> <amount in base units> [--tab 2] [--agent g1...] [--pkg gno.land/r/<ns>/bartabv6]

It calls the realm's public Check(tab, agent, payee, amount) through the public RPC (vm/qeval) and prints the answer, e.g.
  allow                      the order would be paid now
  hold:payee-hold            it would wait for the owner (the payee address is new or changed)
  deny:insufficient-balance  it would be refused
The agent defaults to the tab's own agent (read from TabInfo). Exit code 0 for any answer, 1 if the chain gave none.
"""
import argparse, base64, json, re, sys, urllib.parse, urllib.request

ADDR = re.compile(r"g1[02-9ac-hj-np-z]{38}")


def qeval(remote, expr):
    q = urllib.parse.urlencode({"path": '"vm/qeval"', "data": "0x" + expr.encode().hex()})
    with urllib.request.urlopen(f"{remote}/abci_query?{q}", timeout=30) as r:
        res = json.load(r)["result"]["response"]["ResponseBase"]
    if res.get("Error"):
        raise SystemExit(f"the chain refused the query: {(res.get('Log') or str(res['Error']))[:300]}")
    return base64.b64decode(res.get("Data") or b"").decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser(description="Ask a live Bar Tab what it would do with a payment (read only).")
    ap.add_argument("payee")
    ap.add_argument("amount", type=int)
    ap.add_argument("--tab", type=int, default=2)
    ap.add_argument("--agent", default="")
    ap.add_argument("--pkg", default="gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv6")
    ap.add_argument("--remote", default="https://rpc.onyx.testnets.gno.land:443")
    a = ap.parse_args()
    if not ADDR.fullmatch(a.payee) or (a.agent and not ADDR.fullmatch(a.agent)):
        raise SystemExit("payee and agent must be g1 addresses")
    if not re.fullmatch(r"gno\.land/r/[a-z0-9_/]+", a.pkg) or not 1 <= a.tab <= 10 ** 6 or not 1 <= a.amount < 2 ** 63:
        raise SystemExit("bad --pkg, --tab or amount")
    agent = a.agent
    if not agent:
        try:
            info = qeval(a.remote, f"{a.pkg}.TabInfo({a.tab})")
        except SystemExit as e:
            raise SystemExit(f"tab {a.tab} not found on {a.pkg}" if "no such tab" in str(e) else str(e))
        m = re.search(r'\\"agent\\":\\"(g1[0-9a-z]{38})\\"', info)
        if not m:
            raise SystemExit(f"tab {a.tab} not found on {a.pkg}")
        agent = m.group(1)
    out = qeval(a.remote, f'{a.pkg}.Check({a.tab}, "{agent}", "{a.payee}", {a.amount})')
    vals = re.findall(r'\("([a-z0-9-]*)" string\)', out)
    if len(vals) != 2:
        print("no answer from Check: " + out.strip()[:300], file=sys.stderr)
        sys.exit(1)
    print(f"{a.pkg} tab {a.tab}: agent {agent} paying {a.amount} to {a.payee}")
    print(vals[0] + (":" + vals[1] if vals[1] else ""))


if __name__ == "__main__":
    main()
