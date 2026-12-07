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
        self.assertEqual([t["name"] for t in tools], ["bartab_order", "bartab_tab_status", "bartab_ledger"])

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


if __name__ == "__main__":
    unittest.main(verbosity=1)
