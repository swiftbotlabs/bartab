#!/usr/bin/env python3
"""Check a live Bar Tab token tab from the public RPC, with nothing installed (Python 3.9+ standard library, read only, no keys).

  python3 scripts/check_live.py                       # bartabv4 tab 2 on onyx-1 (defaults below)
  python3 scripts/check_live.py --tab 2 --pkg gno.land/r/<ns>/bartabv4 --remote https://rpc.onyx.testnets.gno.land:443

It prints what the chain says, then the checks; exit 0 only if every check holds:
  1. the tab is a token tab and its swap list is on the page;
  2. the ledger has a filled swap ("got N <SYM> -> owner") and refusals written down like payments;
  3. the router's allowance from the realm is 0 now (each swap approves the exact amount and resets it);
  4. the realm holds at least what its open tabs say they hold, in the tab's token.
"""
import argparse, base64, json, re, sys, urllib.parse, urllib.request

ROUTER = "gno.land/r/gnoswap/router"


def abci(remote, path, data):
    q = urllib.parse.urlencode({"path": f'"{path}"', "data": "0x" + data.encode().hex()})
    with urllib.request.urlopen(f"{remote}/abci_query?{q}", timeout=30) as r:
        res = json.load(r)["result"]["response"]["ResponseBase"]
    if res.get("Error"):
        raise SystemExit(f"query {path} {data[:80]!r} failed: {res.get('Log') or res['Error']}")
    return base64.b64decode(res.get("Data") or b"").decode("utf-8", "replace")


def qeval(remote, expr):
    return abci(remote, "vm/qeval", expr)


def ints(s):
    return [int(x) for x in re.findall(r"\((-?\d+) int(?:64)?\)", s)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", default="gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv4")
    ap.add_argument("--tab", default="2")
    ap.add_argument("--remote", default="https://rpc.onyx.testnets.gno.land:443")
    a = ap.parse_args()
    page = abci(a.remote, "vm/qrender", f"{a.pkg}:tab/{a.tab}")
    home = abci(a.remote, "vm/qrender", f"{a.pkg}:")
    unit = re.search(r"^\| Unit \| (\S+) \|$", page, re.M)
    token = unit.group(1) if unit else ""
    realm = re.search(r"approve this realm \(`(g1[0-9a-z]{38})`\)", home)
    router = re.search(r"Realm address \| `(g1[0-9a-z]{38})`", abci(a.remote, "vm/qrender", ROUTER + ":"))
    ledger = page[page.find("## Ledger"):] if "## Ledger" in page else ""
    swaps = re.findall(r"\*\*(?:swap|approve)\*\*.*?got (\d+) (\w+) → owner", ledger)
    refusals = re.findall(r"⛔ refused: ([^·\n]+)", ledger)
    print(f"tab {a.tab} on {a.pkg}: unit {token or 'GNOT'}")
    print(f"filled swaps on the ledger: {len(swaps)} " + ", ".join(f"{n} {s}" for n, s in swaps))
    print(f"refusals on the ledger: {len(refusals)} (" + "; ".join(r.strip() for r in refusals[:6]) + ")")
    checks = []
    checks.append(("token tab with a swap list", bool(token) and "## Swaps the agent may order" in page))
    checks.append(("a filled swap, bought tokens sent to the owner", len(swaps) > 0))
    checks.append(("refusals are on the ledger", len(refusals) > 0))
    if token and realm and router:
        tok_pkg = token.rsplit(".", 1)[0]
        allowance = ints(qeval(a.remote, f'{tok_pkg}.Allowance("{realm.group(1)}", "{router.group(1)}")'))
        held = ints(qeval(a.remote, f'{tok_pkg}.BalanceOf("{realm.group(1)}")'))
        bal = re.search(r"^\| Balance \| (\d+) ", page, re.M)
        print(f"router allowance from the realm: {allowance}; realm holds {held} {token}; this tab says {bal.group(1) if bal else '?'}")
        checks.append(("router allowance is 0 between swaps", allowance == [0]))
        checks.append(("the realm holds at least this tab's balance", bool(held and bal) and held[0] >= int(bal.group(1))))
    else:
        checks.append(("realm and router addresses readable", False))
    for name, ok in checks:
        print(("PASS  " if ok else "FAIL  ") + name)
    sys.exit(0 if all(ok for _, ok in checks) else 1)


if __name__ == "__main__":
    main()
