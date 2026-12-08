#!/usr/bin/env python3
"""Offline tests for bartab-mcp (no chain, no gnokey): protocol, input checks, answer parsing. Runs in CI.
  python3 -m unittest mcp/test_bartab_mcp.py      (or: python3 mcp/test_bartab_mcp.py)
The live test against a real realm is mcp/e2e_gnodev.py."""
import io, json, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bartab_mcp as m  # noqa: E402

BREWERY = "g17w7d9sdpd08ls2q57y4h5vm8p67mxg98rqwm84"
CFG = {"BARTAB_PKG": "gno.land/r/barkeep/bartab", "BARTAB_TAB": "2", "BARTAB_KEY": "agent", "BARTAB_REMOTE": "127.0.0.1:26657",
       "BARTAB_CHAINID": "dev"}
PAGE = """height: 0
data: # Tab 2: open

| | |
|---|---|
| Owner | `g18atwwkq5ncg402trc55drhh0vu7kamvjt5axpa` |
| Balance | 0.96 GNOT |
| Spent today (UTC day 2026-12-07, resets at 00:00 UTC) | 0.04 GNOT of 0.25 GNOT `█░░░░░░░░░` |
| Per payment | up to 0.1 GNOT without approval |

## Payees

| Name | Address | Usable |
|---|---|---|
| brewery | `g17w7d9sdpd08ls2q57y4h5vm8p67mxg98rqwm84` | now |

## Waiting for you (1)

| # | To | Amount | Why held | |
|---|---|---:|---|---|
| 1 | bard | 0.15 GNOT | over the per-payment cap | [Approve](/r/x$help&func=Approve) · [Reject](/r/x$help&func=Reject) |

## Ledger (newest first)

- `12-06 10:25:35` **order** 0.01 GNOT: ⛔ refused: not a payee · _tip_
- `12-06 10:25:33` **order** 0.04 GNOT → brewery: ✅ paid · _keg_
"""


class Fake:
    def __init__(self, out="", rc=0):
        self.out, self.rc, self.calls = out, rc, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        return type("P", (), {"returncode": self.rc, "stdout": self.out.encode(), "stderr": b""})()


def bt(out="", rc=0, **extra):
    env = dict(CFG, **extra)
    f = Fake(out, rc)
    return m.BarTab(m.load_config(env), runner=f), f


def call(b, name, args):
    return m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, b)["result"]


class T(unittest.TestCase):
    def test_initialize_and_list(self):
        b, _ = bt()
        r = m.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}, b)
        self.assertEqual(r["result"]["protocolVersion"], "2024-11-05")
        self.assertIsNone(m.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, b))
        tools = m.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, b)["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["bartab_order", "bartab_check", "bartab_tab_status", "bartab_ledger", "bartab_quote", "bartab_swap"])

    def test_answers(self):
        for out, outcome in [('("allow" string)\nTX HASH: abc', "PAID"), ('("hold:3:over-daily-cap" string)', "HELD"),
                             ('("deny:frozen" string)', "REFUSED")]:
            b, f = bt(out)
            r = call(b, "bartab_order", {"to": BREWERY, "amount_ugnot": 5, "memo": "m", "retry_key": "k1"})
            self.assertFalse(r["isError"]); self.assertEqual(r["structuredContent"]["outcome"], outcome)
            cmd = f.calls[0]
            self.assertEqual(cmd[cmd.index("-func") + 1], "Order")
            self.assertEqual(cmd[-1], "agent")  # always the agent key from config, never caller-chosen
            self.assertEqual(cmd[cmd.index("-args") + 1], "2")  # always the configured tab

    def test_tx_failure_is_tool_error(self):
        b, _ = bt("Error: insufficient funds", rc=1)
        r = call(b, "bartab_order", {"to": BREWERY, "amount_ugnot": 5, "memo": "m", "retry_key": "k"})
        self.assertTrue(r["isError"]); self.assertIn("nothing was paid", r["content"][0]["text"])

    def test_bad_inputs_never_reach_gnokey(self):
        bad = [{"to": "g1xyz", "amount_ugnot": 1, "memo": "", "retry_key": "k"},
               {"to": BREWERY, "amount_ugnot": 0, "memo": "", "retry_key": "k"},
               {"to": BREWERY, "amount_ugnot": "5", "memo": "", "retry_key": "k"},
               {"to": BREWERY, "amount_ugnot": True, "memo": "", "retry_key": "k"},
               {"to": BREWERY, "amount_ugnot": 2 ** 63, "memo": "", "retry_key": "k"},
               {"to": BREWERY, "amount_ugnot": 1, "memo": "", "retry_key": "-func Freeze"},
               {"to": BREWERY, "amount_ugnot": 1, "memo": "", "retry_key": ""},
               {"to": BREWERY, "amount_ugnot": 1, "memo": "", "retry_key": "k", "tab": 1}]
        for a in bad:
            b, f = bt('("allow" string)')
            self.assertTrue(call(b, "bartab_order", a)["isError"], a)
            self.assertEqual(f.calls, [], a)

    def test_memo_sanitised(self):
        b, f = bt('("allow" string)')
        call(b, "bartab_order", {"to": BREWERY, "amount_ugnot": 1, "memo": "keg`$(x)\n" + "a" * 200, "retry_key": "k"})
        memo = f.calls[0][f.calls[0].index("-args") + 7]
        self.assertNotIn("`", memo); self.assertNotIn("$", memo); self.assertLessEqual(len(memo), 80)

    def test_rate_limit(self):
        b, f = bt('("allow" string)', BARTAB_MAX_ORDERS_PER_MIN="3")
        res = [call(b, "bartab_order", {"to": BREWERY, "amount_ugnot": 1, "memo": "", "retry_key": f"k{i}"})["isError"]
               for i in range(5)]
        self.assertEqual(res, [False, False, False, True, True]); self.assertEqual(len(f.calls), 3)

    def test_status_and_ledger_parse(self):
        b, f = bt(PAGE)
        st = call(b, "bartab_tab_status", {})["structuredContent"]
        self.assertEqual((st["status"], st["balance"], st["spent_today"]), ("open", "0.96 GNOT", "0.04 GNOT of 0.25 GNOT"))
        self.assertEqual(st["payees"][0]["name"], "brewery"); self.assertEqual(len(st["waiting_for_owner"]), 1)
        self.assertNotIn("$help", st["waiting_for_owner"][0])  # action links stripped
        self.assertIn("gno.land/r/barkeep/bartab:tab/2", f.calls[0])
        lg = call(b, "bartab_ledger", {"limit": 1})["structuredContent"]
        self.assertEqual(len(lg["newest_first"]), 1); self.assertIn("refused", lg["newest_first"][0])
        self.assertTrue(call(b, "bartab_ledger", {"limit": 99})["isError"])

    def test_protocol_errors(self):
        b, _ = bt()
        self.assertEqual(m.handle({"jsonrpc": "2.0", "id": 1, "method": "nope"}, b)["error"]["code"], -32601)
        self.assertEqual(m.handle([1], b)["error"]["code"], -32600)
        self.assertIn("error", m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "Freeze"}}, b))
        out = io.StringIO()
        m.serve(b, io.BytesIO(b"{bad\n" + b'{"a":"' + b"x" * (1 << 20) + b'"}\n' + b'{"jsonrpc":"2.0","id":7,"method":"ping"}\n'), out)
        codes = [json.loads(x).get("error", {}).get("code") or json.loads(x)["id"] for x in out.getvalue().splitlines()]
        self.assertEqual(codes, [-32700, -32600, 7])

    def test_swap_and_quote(self):
        tok_page = PAGE.replace("| Balance | 0.96 GNOT |", "| Unit | wugnot, wrapped GNOT: amounts are shown in GNOT (1 GNOT = 1,000,000 wugnot) · `gno.land/r/gnoland/wugnot.wugnot` |\n| Balance | 2.5 GNOT (wugnot) |")
        tok_page += "\n## Swaps the agent may order\n\n| Buys | x |\n|---|---|\n| GNS `gno.land/r/gnoswap/gns.GNS` | 100 bps (1%) |\n"
        GNS = "gno.land/r/gnoswap/gns.GNS"
        # quote: one render (unit check), then the router's DrySwapRoute through vm/qeval
        outs = iter([tok_page, '("500000" string)\n("2086000" string)\n(undefined)\n'])
        calls = []
        def seq(cmd, **kw):
            calls.append(cmd)
            return type("P", (), {"returncode": 0, "stdout": next(outs).encode(), "stderr": b""})()
        b = m.BarTab(m.load_config(CFG), runner=seq)
        r = call(b, "bartab_quote", {"buy_token": GNS, "fee_tier": 3000, "amount_in": 500000})
        self.assertFalse(r["isError"])
        self.assertEqual(r["structuredContent"]["quote_out"], 2086000)
        self.assertIn("gno.land/r/gnoland/wugnot.wugnot:gno.land/r/gnoswap/gns.GNS:3000", calls[1][4])
        # status shows the unit and the swap list
        b, f = bt(tok_page)
        st = call(b, "bartab_tab_status", {})["structuredContent"]
        self.assertEqual(st["unit"], "gno.land/r/gnoland/wugnot.wugnot")
        self.assertEqual(st["swaps_allowed"], [{"buy_token": GNS, "max_slip_bps": 100}])
        # a GNOT tab can't quote
        b, f = bt(PAGE)
        self.assertTrue(call(b, "bartab_quote", {"buy_token": GNS, "fee_tier": 3000, "amount_in": 5})["isError"])
        # swap: answers parsed like orders; the tx calls SwapOrder with the arguments in order
        b, f = bt('("allow" string)\nTX HASH: abc\n')
        r = call(b, "bartab_swap", {"buy_token": GNS, "fee_tier": 3000, "amount_in": 500000, "min_out": 2070000, "memo": "buy", "retry_key": "s1"})
        self.assertEqual(r["structuredContent"]["outcome"], "PAID")
        cmd = f.calls[0]
        self.assertEqual(cmd[cmd.index("-func") + 1], "SwapOrder")
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "-args"], ["2", GNS, "3000", "500000", "2070000", "buy", "s1"])
        b, f = bt('("deny:min-out-below-quote" string)\n')
        r = call(b, "bartab_swap", {"buy_token": GNS, "fee_tier": 3000, "amount_in": 500000, "min_out": 1, "memo": "", "retry_key": "s2"})
        self.assertEqual(r["structuredContent"]["outcome"], "REFUSED")
        # bad inputs never reach gnokey
        for bad in ({"buy_token": "GNS"}, {"fee_tier": 42}, {"amount_in": 0}, {"min_out": -1}, {"retry_key": "a b"}, {"extra": 1}):
            b, f = bt('("allow" string)')
            args = dict({"buy_token": GNS, "fee_tier": 3000, "amount_in": 5, "min_out": 5, "memo": "", "retry_key": "k"}, **bad)
            self.assertTrue(call(b, "bartab_swap", args)["isError"], bad)
            self.assertEqual(f.calls, [], bad)

    def test_route_swap(self):
        """via_token: two pools (GNS -> wugnot -> tUSD), quoted and ordered with SwapRouteOrder and the same route string."""
        GNS, WUG = "gno.land/r/gnoswap/gns.GNS", "gno.land/r/gnoland/wugnot.wugnot"
        TUSD = "gno.land/r/g14czcnuxrsl9erkuwzh406rc73629rg7swqymqs/tusd.tUSD"
        gns_page = PAGE.replace("| Balance | 0.96 GNOT |", "| Unit | GNS · `" + GNS + "` · 6 decimals |\n| Balance | 10.428515 GNS |")
        route = f"{GNS}:{WUG}:3000*POOL*{WUG}:{TUSD}:500"
        outs = iter([gns_page, '("1000000" string)\n("236361" string)\n(undefined)\n', gns_page, '("allow" string)\nTX HASH: r1\n'])
        calls = []
        def seq(cmd, **kw):
            calls.append(cmd)
            return type("P", (), {"returncode": 0, "stdout": next(outs).encode(), "stderr": b""})()
        b = m.BarTab(m.load_config(CFG), runner=seq)
        r = call(b, "bartab_quote", {"buy_token": TUSD, "fee_tier": 3000, "amount_in": 1000000, "via_token": WUG, "via_fee_tier": 500})
        self.assertFalse(r["isError"], r)
        self.assertEqual(r["structuredContent"]["quote_out"], 236361)
        self.assertEqual(r["structuredContent"]["route"], route)
        self.assertIn(f'"EXACT_IN","{route}","100","1")', calls[1][4])
        r = call(b, "bartab_swap", {"buy_token": TUSD, "fee_tier": 3000, "amount_in": 1000000, "min_out": 234000, "memo": "pay",
                                    "retry_key": "r1", "via_token": WUG, "via_fee_tier": 500})
        self.assertEqual(r["structuredContent"]["outcome"], "PAID")
        cmd = calls[3]
        self.assertEqual(cmd[cmd.index("-func") + 1], "SwapRouteOrder")
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "-args"], ["2", TUSD, route, "1000000", "234000", "pay", "r1"])
        # a bad via never reaches gnokey: the tab's own token, the token bought, junk, a via fee without a via token
        for bad in ({"via_token": TUSD}, {"via_token": "wugnot"}, {"via_fee_tier": 500}, {"via_token": WUG, "via_fee_tier": 7}):
            b, f = bt('("allow" string)')
            args = dict({"buy_token": TUSD, "fee_tier": 3000, "amount_in": 5, "min_out": 5, "memo": "", "retry_key": "k"}, **bad)
            self.assertTrue(call(b, "bartab_swap", args)["isError"], bad)
            self.assertEqual(f.calls, [], bad)

    def test_config_checks(self):
        for k, v in [("BARTAB_PKG", "gno.land/p/x/y"), ("BARTAB_TAB", "0"), ("BARTAB_KEY", "a b"),
                     ("BARTAB_REMOTE", "file:///etc"), ("BARTAB_CHAINID", "")]:
            with self.assertRaises(m.ConfigError, msg=k):
                m.load_config(dict(CFG, **{k: v}))
        link = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".pwlink-test")
        try:
            os.symlink("/etc/hostname", link)
            with self.assertRaises(m.ConfigError):
                m.load_config(dict(CFG, BARTAB_PASSWORD_FILE=link))
        finally:
            os.path.lexists(link) and os.remove(link)



class CheckTool(unittest.TestCase):
    AGENT = "g1nzm8l2fhvfcd034p3ahq7g02w96nja9v29yp5s"

    def test_check_reads_the_realm_and_sends_nothing(self):
        b, f = bt('height: 0\ndata: ("hold" string)\n("payee-hold" string)\n', BARTAB_KEY=self.AGENT)
        r = call(b, "bartab_check", {"to": BREWERY, "amount": 300000})
        self.assertFalse(r["isError"]); st = r["structuredContent"]
        self.assertEqual((st["would"], st["reason"], st["answer"]), ("WOULD_HOLD", "payee-hold", "hold:payee-hold"))
        self.assertEqual(len(f.calls), 1); cmd = f.calls[0]
        self.assertEqual(cmd[1:3], ["query", "vm/qeval"]); self.assertNotIn("maketx", cmd)
        self.assertIn(f'gno.land/r/barkeep/bartab.Check(2, "{self.AGENT}", "{BREWERY}", 300000)', cmd)

    def test_check_allow_has_no_reason(self):
        b, _ = bt('data: ("allow" string)\n("" string)\n', BARTAB_KEY=self.AGENT)
        st = call(b, "bartab_check", {"to": BREWERY, "amount": 1})["structuredContent"]
        self.assertEqual((st["would"], st["answer"]), ("WOULD_PAY", "allow"))

    def test_check_agent_from_the_tab_page(self):
        page = PAGE.replace("| Balance |", "| Agent | `" + self.AGENT + "` |\n| Balance |")
        b, f = bt(page)  # key name, not an address: the agent comes from the page; the fake answers the page again -> no Check answer
        r = call(b, "bartab_check", {"to": BREWERY, "amount": 5})
        self.assertTrue(r["isError"]); self.assertIn("no answer from the realm", r["content"][0]["text"])
        self.assertIn(self.AGENT, f.calls[1][f.calls[1].index("-data") + 1])

    def test_check_rejects_bad_input_before_any_call(self):
        b, f = bt("", BARTAB_KEY=self.AGENT)
        for args in ({"to": "nope", "amount": 1}, {"to": BREWERY, "amount": 0}, {"to": BREWERY, "amount": True},
                     {"to": BREWERY, "amount": 1, "memo": "x"}, {"to": BREWERY + '", "x', "amount": 1}):
            self.assertTrue(call(b, "bartab_check", args)["isError"], args)
        self.assertEqual(f.calls, [])

    def test_check_odd_answer_is_an_error(self):
        b, _ = bt('data: ("paid" string)\n("" string)\n', BARTAB_KEY=self.AGENT)
        self.assertTrue(call(b, "bartab_check", {"to": BREWERY, "amount": 1})["isError"])

if __name__ == "__main__":
    unittest.main(verbosity=1)
