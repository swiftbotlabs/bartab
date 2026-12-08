#!/usr/bin/env python3
"""Check a live Bar Tab token tab from the public RPC, with nothing installed (Python 3.9+ standard library, read only, no keys).

  python3 scripts/check_live.py                       # bartabv5 tab 1 on onyx-1 (defaults below)
  python3 scripts/check_live.py --tab 2 --pkg gno.land/r/<ns>/bartabv4 --remote https://rpc.onyx.testnets.gno.land:443

It prints what the chain says, then the checks; exit 0 only if every check holds:
  1. the tab is a token tab and its swap list is on the page;
  2. the ledger has a filled swap ("got N <SYM> -> owner") and refusals written down like payments;
  3. the router's allowance from the realm is 0 now (each swap approves the exact amount and resets it);
  4. the realm holds at least what the tab says it holds, in the tab's token.
On v5 (the realm has TabInfo) it reads the tab as JSON and also checks:
  5. a filled multi-pool swap (a route through a middle token, "via ...");
  6. a payee address still in its hold period was held, not paid.
  --skip route,payee-hold leaves out 5 or 6 for a run that never ordered them (they are printed as SKIP, never as PASS).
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


def tab_info(remote, pkg, tab):
    """The tab as JSON from TabInfo (v5), or None on a realm without it (v4)."""
    q = urllib.parse.urlencode({"path": '"vm/qeval"', "data": "0x" + f"{pkg}.TabInfo({tab})".encode().hex()})
    with urllib.request.urlopen(f"{remote}/abci_query?{q}", timeout=30) as r:
        res = json.load(r)["result"]["response"]["ResponseBase"]
    if res.get("Error"):
        return None
    out = base64.b64decode(res.get("Data") or b"").decode("utf-8")
    m = re.fullmatch(r'\((".*") string\)\s*', out, re.S)
    if not m:
        raise SystemExit("TabInfo answered something unexpected: " + out[:120])
    return json.loads(json.loads(m.group(1)))


def human(n, dec):
    s = str(n).rjust(dec + 1, "0")
    w, f = (s[:-dec], s[-dec:].rstrip("0")) if dec else (s, "")
    return w + ("." + f if f else "")


def check_v5(a, t):
    home = abci(a.remote, "vm/qrender", f"{a.pkg}:")
    realm = re.search(r"approve this realm \(`(g1[0-9a-z]{38})`\)", home)
    router = re.search(r"Realm address \| `(g1[0-9a-z]{38})`", abci(a.remote, "vm/qrender", ROUTER + ":"))
    dec = 6 if t["symbol"] == "wugnot" else t["decimals"]
    unit = "GNOT" if t["symbol"] == "wugnot" else t["symbol"]
    led = t["ledger"]
    filled = [e for e in led if e["action"] in ("swap", "approve") and e["decision"] == "allow" and "→ owner" in e["note"]]
    routed = [e for e in filled if " via " in e["note"]]
    refused = [e for e in led if e["decision"].startswith("deny:")]
    held_payee = [e for e in led if e["decision"] == "hold:payee-hold"]
    print(f"tab {a.tab} on {a.pkg}: {t['symbol']} ({t['token'] or 'GNOT'}), balance {human(t['balance'], dec)} {unit}, "
          f"spent today {human(t['spentToday'], dec)} of {human(t['dailyCap'], dec)}, payee hold {t['payeeHoldSecs']} s")
    print(f"swap list: " + ", ".join(f"{s['symbol']} (max {s['maxSlipBps']} bps under quote)" for s in t["swapOuts"]))
    for e in filled:
        print(f"  filled swap #{e['seq']}: {e['note']}")
    print(f"refusals on the ledger: {len(refused)} (" + "; ".join(e["decision"][5:] for e in refused[:6]) + ")")
    print(f"held for a payee still on hold: {len(held_payee)}; waiting for the owner now: {len(t['pending'])}")
    checks = [("token tab with a swap list", bool(t["token"]) and len(t["swapOuts"]) > 0),
              ("a filled swap, bought tokens sent to the owner", len(filled) > 0),
              ("refusals are on the ledger", len(refused) > 0)]
    skipped = []
    for key, name, ok in (("route", "a filled multi-pool swap (a route through a middle token)", len(routed) > 0),
                          ("payee-hold", "a payee address in its hold period was held, not paid", len(held_payee) > 0)):
        (skipped.append(name) if key in a.skip else checks.append((name, ok)))
    if realm and router:
        tok_pkg = t["token"].rsplit(".", 1)[0]
        allowance = ints(qeval(a.remote, f'{tok_pkg}.Allowance("{realm.group(1)}", "{router.group(1)}")'))
        held = ints(qeval(a.remote, f'{tok_pkg}.BalanceOf("{realm.group(1)}")'))
        print(f"router allowance from the realm: {allowance}; realm holds {held} base units; this tab says {t['balance']}")
        checks.append(("router allowance is 0 between swaps", allowance == [0]))
        checks.append(("the realm holds at least this tab's balance", bool(held) and held[0] >= t["balance"]))
    else:
        checks.append(("realm and router addresses readable", False))
    for name, ok in checks:
        print(("PASS  " if ok else "FAIL  ") + name)
    for name in skipped:
        print("SKIP  " + name + " (not part of this run)")
    sys.exit(0 if all(ok for _, ok in checks) else 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", default="gno.land/r/g1n8s3sg4yegu8awzxl7e094vhtcxkw6a4lvxq44/bartabv5")
    ap.add_argument("--tab", default="1")
    ap.add_argument("--remote", default="https://rpc.onyx.testnets.gno.land:443")
    ap.add_argument("--skip", default="", help="comma list of v5 checks to leave out: route, payee-hold")
    a = ap.parse_args()
    a.skip = {x for x in a.skip.split(",") if x}
    if a.skip - {"route", "payee-hold"}:
        raise SystemExit("--skip takes route and/or payee-hold")
    if not re.fullmatch(r"\d{1,6}", a.tab) or not re.fullmatch(r"gno\.land/r/[a-z0-9_/]+", a.pkg):
        raise SystemExit("bad --tab or --pkg")
    info = tab_info(a.remote, a.pkg, a.tab)
    if info is not None:
        return check_v5(a, info)
    page = abci(a.remote, "vm/qrender", f"{a.pkg}:tab/{a.tab}")
    home = abci(a.remote, "vm/qrender", f"{a.pkg}:")
    unit = re.search(r"^\| Unit \| (\S+) \|$", page, re.M)  # v4 page: the bare registry key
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
