#!/usr/bin/env python3
"""End-to-end test of bartab-mcp against a local gnodev: an MCP client (this script) starts the server over stdio, exactly
as Claude Code / Cursor would, and an agent's three orders come back PAID, HELD and REFUSED from the real realm.

  1. start gnodev in the repo root with the owner and agent funded, e.g.
       gnodev local -no-watch -node-rpc-listener 127.0.0.1:36657 -add-account <owner g1>=100000000000ugnot \
                    -add-account <agent g1>=10000000000ugnot -home <keys>
  2. GNOKEY=gnokey GNOHOME=<keys> PASSWORD_FILE=<file> OWNER=owner AGENT=agent BREWERY=g1.. BARD=g1.. STRANGER=g1.. \
       REMOTE=127.0.0.1:36657 python3 -u mcp/e2e_gnodev.py

The OWNER key opens tab N (0.1 GNOT per payment, 0.25 GNOT a day, no payee hold) and adds brewery + bard; from then on
only the MCP server (holding the AGENT key) acts. Exit 0 only if every check passes.
"""
import json, os, re, subprocess, sys, time

E = os.environ
HERE = os.path.dirname(os.path.abspath(__file__))
for k in ("GNOHOME", "PASSWORD_FILE", "OWNER", "AGENT", "BREWERY", "BARD", "STRANGER", "REMOTE"):
    if not E.get(k):
        sys.exit(f"{k} not set")
GNOKEY, PKG, CHAIN = E.get("GNOKEY", "gnokey"), E.get("PKG", "gno.land/r/barkeep/bartab"), E.get("CHAINID", "dev")
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""), flush=True)
    if not cond:
        FAILS.append(name)


def owner_call(fn, *args, send=""):
    cmd = [GNOKEY, "maketx", "call", "-home", E["GNOHOME"], "-pkgpath", PKG, "-func", fn]
    for a in args:
        cmd += ["-args", str(a)]
    if send:
        cmd += ["-send", send]
    cmd += ["-gas-fee", "1000000ugnot", "-gas-wanted", "50000000", "-broadcast", "-chainid", CHAIN, "-remote", E["REMOTE"],
            "-insecure-password-stdin", E["OWNER"]]
    p = subprocess.run(cmd, stdin=open(E["PASSWORD_FILE"]), capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        sys.exit(f"owner {fn} failed: " + (p.stdout + p.stderr).strip().splitlines()[-1][:300])
    m = re.search(r"^\((\S+) int\)$", p.stdout, re.M)
    return m.group(1) if m else ""


class Client:
    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "bartab_mcp.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.n = 0

    def send(self, obj):
        self.p.stdin.write((json.dumps(obj) + "\n").encode()); self.p.stdin.flush()

    def raw(self, data):
        self.p.stdin.write(data); self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def req(self, method, params=None):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        resp = json.loads(self.p.stdout.readline())
        assert resp.get("id") == self.n, resp
        return resp

    def tool(self, name, args):
        r = self.req("tools/call", {"name": name, "arguments": args})["result"]
        return r, r.get("structuredContent")

    def close(self):
        self.p.stdin.close(); self.p.wait(timeout=10)


def main():
    tab = owner_call("OpenTab", agent_addr(), 100000, 250000, 0, 0, send="1000000ugnot")
    check("owner opened a tab", tab.isdigit(), tab)
    owner_call("SetPayee", tab, "brewery", E["BREWERY"])
    owner_call("SetPayee", tab, "bard", E["BARD"])
    time.sleep(1.5)  # gnodev block time: let the payee add land before a same-second order

    env = {"PATH": os.environ.get("PATH", ""), "BARTAB_PKG": PKG, "BARTAB_TAB": tab, "BARTAB_KEY": E["AGENT"],
           "BARTAB_REMOTE": E["REMOTE"], "BARTAB_CHAINID": CHAIN, "BARTAB_PASSWORD_FILE": E["PASSWORD_FILE"],
           "GNOKEY": GNOKEY, "GNOHOME": E["GNOHOME"]}
    c = Client(env)
    init = c.req("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "e2e", "version": "0"}})["result"]
    check("initialize: protocol + server name", init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "bartab-mcp")
    c.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    names = [t["name"] for t in c.req("tools/list")["result"]["tools"]]
    check("tools/list: exactly order, status, ledger", names == ["bartab_order", "bartab_tab_status", "bartab_ledger"], names)

    run = time.strftime("%H%M%S")
    _, r1 = c.tool("bartab_order", {"to": E["BREWERY"], "amount_ugnot": 40000, "memo": "keg", "retry_key": run + "-keg"})
    print("  keg     ->", r1)
    check("order to brewery 0.04 GNOT is PAID", r1 and r1["outcome"] == "PAID" and r1["tx"])
    _, r2 = c.tool("bartab_order", {"to": E["BARD"], "amount_ugnot": 150000, "memo": "ballad", "retry_key": run + "-ballad"})
    print("  ballad  ->", r2)
    check("order to bard 0.15 GNOT (over 0.1 cap) is HELD", r2 and r2["outcome"] == "HELD" and r2["reason"] == "over-per-payment")
    _, r3 = c.tool("bartab_order", {"to": E["STRANGER"], "amount_ugnot": 10000, "memo": "tip", "retry_key": run + "-tip"})
    print("  tip     ->", r3)
    check("order to a stranger is REFUSED", r3 and r3["outcome"] == "REFUSED" and r3["reason"] == "unknown-payee")
    _, r4 = c.tool("bartab_order", {"to": E["BREWERY"], "amount_ugnot": 40000, "memo": "keg again", "retry_key": run + "-keg"})
    print("  retry   ->", r4)
    check("retry with the same key: same answer", r4 and r4["outcome"] == "PAID")

    _, st = c.tool("bartab_tab_status", {})
    print("  status  ->", json.dumps(st, ensure_ascii=False))
    check("status: balance 0.96 GNOT (one keg paid, the retry paid nothing)", st and st["balance"].startswith("0.96"), st and st["balance"])
    check("status: one order waiting for the owner", st and len(st["waiting_for_owner"]) == 1)
    check("status: two payees", st and [p["name"] for p in st["payees"]] == ["brewery", "bard"])
    _, lg = c.tool("bartab_ledger", {"limit": 5})
    for ln in lg["newest_first"]:
        print("  ledger  ->", ln)
    text = "\n".join(lg["newest_first"])
    check("ledger: refusal, hold and payment are on-chain",
          "refused" in lg["newest_first"][0] and "held" in lg["newest_first"][1] and "paid" in lg["newest_first"][2], text)

    # bad input: the server must refuse before any transaction
    for args, why in [({"to": "g1notanaddress", "amount_ugnot": 1, "memo": "x", "retry_key": "k"}, "bad address"),
                      ({"to": E["BREWERY"], "amount_ugnot": -5, "memo": "x", "retry_key": "k"}, "negative amount"),
                      ({"to": E["BREWERY"], "amount_ugnot": True, "memo": "x", "retry_key": "k"}, "boolean amount"),
                      ({"to": E["BREWERY"], "amount_ugnot": 1, "memo": "x", "retry_key": "a b;rm -rf"}, "bad retry key"),
                      ({"to": E["BREWERY"], "amount_ugnot": 1, "memo": "x", "retry_key": "k", "tabID": 1}, "extra arg (other tab)")]:
        r, _ = c.tool("bartab_order", args)
        check("rejects " + why, r.get("isError") is True, r)
    r = c.req("tools/call", {"name": "bartab_approve", "arguments": {}})
    check("no owner tools (approve is not a tool)", "error" in r)
    check("parse error answered", c.raw(b"{not json\n")["error"]["code"] == -32700)
    check("oversized message refused", c.raw(b'{"x":"' + b"a" * (1 << 20) + b'"}\n')["error"]["code"] == -32600)
    _, st2 = c.tool("bartab_tab_status", {})
    check("bad inputs moved nothing (balance unchanged)", st2["balance"] == st["balance"])
    c.close()
    print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}", flush=True)
    sys.exit(1 if FAILS else 0)


def agent_addr():
    out = subprocess.run([GNOKEY, "list", "-home", E["GNOHOME"]], capture_output=True, text=True).stdout
    m = re.search(r" " + re.escape(E["AGENT"]) + r" \(.*?addr: (g1[0-9a-z]{38})", out)
    if not m:
        sys.exit("agent key not found")
    return m.group(1)


if __name__ == "__main__":
    main()
