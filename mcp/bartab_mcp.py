#!/usr/bin/env python3
"""bartab-mcp: a Model Context Protocol server (stdio) that lets any MCP agent spend from ONE Bar Tab, and nothing else.

Tools (all scoped to the one tab and realm in the config below):
  bartab_order(to, amount_ugnot, memo, retry_key)  ->  sends a real `Order` tx signed with the AGENT key.
                                                       The realm answers paid / held for the owner / refused.
  bartab_check(to, amount)                         ->  read only: asks the realm's public Check() what it WOULD answer
                                                       (pay / hold / refuse, with the reason) before anything is sent.
  bartab_tab_status()                              ->  balance, spent today, caps, payees, orders waiting for the owner
  bartab_ledger(limit)                             ->  the tab's on-chain ledger, newest first (refusals included)
  bartab_quote(buy_token, fee_tier, amount_in[, via_token, via_fee_tier])
                                                   ->  the Gnoswap router's own on-chain quote (read only)
  bartab_swap(buy_token, fee_tier, amount_in, min_out, memo, retry_key[, via_token, via_fee_tier])
                                                   ->  on a token tab: sends a real `SwapOrder` tx. The realm checks the
                                                       same rules as a payment plus the owner's swap list and a floor under
                                                       the router's quote; what is bought goes to the OWNER, not the agent.

The server never holds the owner key and exposes no owner function (no Approve, Freeze, SetPayee ...): the limits live
in the realm, so the agent can't talk its way past them. Keys stay in gnokey; this process never reads key material.
Python 3.9+ standard library only. Reads and writes go through the `gnokey` binary.

Config (environment):
  BARTAB_PKG       realm path, e.g. gno.land/r/<ns>/bartabv3                                     (required)
  BARTAB_TAB       the tab id this agent may use                                                   (required)
  BARTAB_KEY       gnokey key name (or address) of the tab's AGENT key                              (required)
  BARTAB_REMOTE    RPC, e.g. https://rpc.onyx.testnets.gno.land:443 or 127.0.0.1:26657             (required)
  BARTAB_CHAINID   e.g. onyx-1 or dev                                                               (required)
  BARTAB_PASSWORD_FILE  file holding the agent key's password (optional; regular file, not a symlink)
  GNOKEY           gnokey binary (default: gnokey on PATH)       GNOHOME  gnokey home (optional)
  BARTAB_GAS_FEE   default 20000ugnot        BARTAB_GAS_WANTED  default 15000000
  BARTAB_MAX_ORDERS_PER_MIN  client-side rate limit on order txs, default 20
"""
import json, os, re, stat, subprocess, sys, time

VERSION = "0.4.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE = 1 << 20  # 1 MiB per JSON-RPC message

ADDR_RE = re.compile(r"g1[02-9ac-hj-np-z]{38}")
PKG_RE = re.compile(r"gno\.land/r/[a-z0-9_]+(/[a-z0-9_]+)*")
REMOTE_RE = re.compile(r"(https?://)?[A-Za-z0-9.-]+:\d{1,5}")


class ConfigError(Exception):
    pass


def load_config(env):
    c = {k: env.get(k, "").strip() for k in ("BARTAB_PKG", "BARTAB_TAB", "BARTAB_KEY", "BARTAB_REMOTE", "BARTAB_CHAINID")}
    for k, v in c.items():
        if not v:
            raise ConfigError(f"{k} not set")
    if not PKG_RE.fullmatch(c["BARTAB_PKG"]):
        raise ConfigError("BARTAB_PKG must look like gno.land/r/<ns>/<name>")
    if not re.fullmatch(r"[1-9]\d{0,8}", c["BARTAB_TAB"]):
        raise ConfigError("BARTAB_TAB must be a positive integer")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", c["BARTAB_KEY"]):
        raise ConfigError("BARTAB_KEY must be a key name or g1 address")
    if not REMOTE_RE.fullmatch(c["BARTAB_REMOTE"]):
        raise ConfigError("BARTAB_REMOTE must be host:port or http(s)://host:port")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", c["BARTAB_CHAINID"]):
        raise ConfigError("BARTAB_CHAINID is malformed")
    pw = env.get("BARTAB_PASSWORD_FILE", "").strip()
    if pw:
        st = os.lstat(pw)  # raises if missing
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise ConfigError("BARTAB_PASSWORD_FILE must be a regular file, not a symlink")
    c["BARTAB_PASSWORD_FILE"] = pw
    c["GNOKEY"] = env.get("GNOKEY", "gnokey")
    c["GNOHOME"] = env.get("GNOHOME", "")
    c["GAS_FEE"] = env.get("BARTAB_GAS_FEE", "20000ugnot")
    c["GAS_WANTED"] = env.get("BARTAB_GAS_WANTED", "15000000")
    if not re.fullmatch(r"\d{1,12}ugnot", c["GAS_FEE"]) or not re.fullmatch(r"\d{1,12}", c["GAS_WANTED"]):
        raise ConfigError("BARTAB_GAS_FEE / BARTAB_GAS_WANTED malformed")
    c["RATE"] = int(env.get("BARTAB_MAX_ORDERS_PER_MIN", "20") or 20)
    c["SWAP_GAS_FEE"] = env.get("BARTAB_SWAP_GAS_FEE", "500000ugnot")
    c["SWAP_GAS_WANTED"] = env.get("BARTAB_SWAP_GAS_WANTED", "250000000")  # a Gnoswap swap used ~165M gas on onyx-1 (12-07)
    if not re.fullmatch(r"\d{1,12}ugnot", c["SWAP_GAS_FEE"]) or not re.fullmatch(r"\d{1,12}", c["SWAP_GAS_WANTED"]):
        raise ConfigError("BARTAB_SWAP_GAS_FEE / BARTAB_SWAP_GAS_WANTED malformed")
    return c


TOKEN_RE = re.compile(r"gno\.land/r/[a-z0-9_]+(/[a-z0-9_]+)*\.[A-Za-z0-9]{1,16}")
FEE_TIERS = (100, 500, 3000, 10000)
ROUTER = "gno.land/r/gnoswap/router"

TOOLS = [
    {
        "name": "bartab_order",
        "description": (
            "Ask the Bar Tab to pay someone from your tab. The realm on gno.land checks the owner's rules before any coin moves "
            "and answers one of: PAID, HELD (waits for the owner to approve: over a cap or a new payee address) or REFUSED "
            "(not an approved payee, frozen, expired, not enough on the tab ...). Reuse the same retry_key when you retry the "
            "same payment: it never pays twice. Amounts are in ugnot (1 GNOT = 1,000,000 ugnot)."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "payee g1 address (must be on the tab's payee list)"},
                "amount_ugnot": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
                "memo": {"type": "string", "maxLength": 80, "description": "what the payment is for"},
                "retry_key": {"type": "string", "maxLength": 64, "description": "idempotency key; same key = same payment"},
            },
            "required": ["to", "amount_ugnot", "memo", "retry_key"],
            "additionalProperties": False,
        },
    },
    {
        "name": "bartab_check",
        "description": (
            "Ask the Bar Tab, without sending anything, what it WOULD do if you ordered a payment of `amount` (in the tab's "
            "base units) to `to` right now: WOULD_PAY, WOULD_HOLD (the owner would have to approve) or WOULD_REFUSE, with "
            "the same reason code the ledger uses. Read only, free (no transaction, no gas). Use it before bartab_order when "
            "you are not sure a payment is allowed."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "payee g1 address"},
                "amount": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807,
                           "description": "in the tab's base units (ugnot, or the token's smallest unit)"},
            },
            "required": ["to", "amount"],
            "additionalProperties": False,
        },
    },
    {
        "name": "bartab_tab_status",
        "description": "Read your tab: status (open, frozen, closed), balance, spent today vs the daily cap, the per-payment cap, "
                       "the approved payees (and which are still on hold), and orders waiting for the owner.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "bartab_ledger",
        "description": "Read your tab's on-chain ledger, newest first: every decision the realm made, refusals included.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10}},
            "additionalProperties": False,
        },
    },
    {
        "name": "bartab_quote",
        "description": "Ask the Gnoswap router (on-chain, read only) how much of buy_token you would get for amount_in of your "
                       "tab's token through the pool with fee_tier (or through two pools via via_token). Use it to set min_out for bartab_swap.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "buy_token": {"type": "string", "description": "registry key of the token to buy, e.g. gno.land/r/gnoswap/gns.GNS"},
                "fee_tier": {"type": "integer", "enum": list(FEE_TIERS)},
                "amount_in": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
                "via_token": {"type": "string", "description": "optional: route through this token (two pools), e.g. gno.land/r/gnoland/wugnot.wugnot"},
                "via_fee_tier": {"type": "integer", "enum": list(FEE_TIERS), "description": "fee tier of the second pool (default: fee_tier)"},
            },
            "required": ["buy_token", "fee_tier", "amount_in"],
            "additionalProperties": False,
        },
    },
    {
        "name": "bartab_swap",
        "description": (
            "On a token tab, buy buy_token on Gnoswap with exactly amount_in of the tab's token, receiving at least min_out. "
            "The realm checks it like a payment to the router (caps, daily cap, payee hold, Freeze) plus the owner's swap list, "
            "and refuses a min_out lower than the router's own quote minus the owner's slippage limit. What is bought goes "
            "straight to the tab's OWNER. Answers PAID, HELD or REFUSED, like bartab_order. Same retry_key = same swap. "
            "With via_token it routes through two pools (e.g. GNS -> wugnot -> tUSD); quote the same route first."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "buy_token": {"type": "string"},
                "fee_tier": {"type": "integer", "enum": list(FEE_TIERS)},
                "amount_in": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
                "min_out": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
                "memo": {"type": "string", "maxLength": 40},
                "retry_key": {"type": "string", "maxLength": 64},
                "via_token": {"type": "string", "description": "optional: route through this token (two pools), e.g. gno.land/r/gnoland/wugnot.wugnot"},
                "via_fee_tier": {"type": "integer", "enum": list(FEE_TIERS), "description": "fee tier of the second pool (default: fee_tier)"},
            },
            "required": ["buy_token", "fee_tier", "amount_in", "min_out", "memo", "retry_key"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    """An error the calling agent should see (isError: true), not a protocol error."""


class BarTab:
    def __init__(self, cfg, runner=subprocess.run):
        self.c = cfg
        self.run = runner
        self.order_times = []

    def _gnokey(self, args, password=False, timeout=90):
        cmd = [self.c["GNOKEY"]] + args
        if self.c["GNOHOME"] and args[:2] == ["maketx", "call"]:
            cmd[3:3] = ["-home", self.c["GNOHOME"]]
        stdin = None
        if password and self.c["BARTAB_PASSWORD_FILE"]:
            cmd.insert(-1, "-insecure-password-stdin")
            stdin = open(self.c["BARTAB_PASSWORD_FILE"], "rb")
        try:
            p = self.run(cmd, stdin=stdin if stdin else subprocess.DEVNULL, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ToolError("gnokey timed out (the chain may be slow); check bartab_ledger before retrying with the SAME retry_key")
        except FileNotFoundError:
            raise ToolError("gnokey binary not found (set GNOKEY)")
        finally:
            if stdin:
                stdin.close()
        out = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
        return p.returncode, out

    # ---- reads
    def render(self):
        rc, out = self._gnokey(["query", "vm/qrender", "-data", f"{self.c['BARTAB_PKG']}:tab/{self.c['BARTAB_TAB']}",
                                "-remote", self.c["BARTAB_REMOTE"]], timeout=30)
        m = re.search(r"^data: ", out, re.M)
        if rc != 0 or not m:
            raise ToolError("could not read the tab: " + last_line(out))
        page = out[m.end():]
        if page.startswith("# No such tab"):
            raise ToolError(f"tab {self.c['BARTAB_TAB']} does not exist on {self.c['BARTAB_PKG']}")
        return page

    def status(self):
        page = self.render()
        sec = sections(page)
        head = re.search(r"^# Tab \d+: (.+)$", page, re.M)
        rows = dict(re.findall(r"^\| ([A-Za-z0-9 (),:-]+) \| (.+) \|$", sec.get("", ""), re.M))
        payees = re.findall(r"^\| (\S+) \| `(g1[0-9a-z]+)` \| (.+) \|$", sec.get("Payees", ""), re.M)
        waiting = [ln for ln in sec.get("Waiting for you", "").splitlines() if re.match(r"^\| \d+ \|", ln)]
        res = {
            "tab": int(self.c["BARTAB_TAB"]), "realm": self.c["BARTAB_PKG"],
            "status": head.group(1).strip() if head else "unknown",
            "unit": unit_key(rows.get("Unit", "")), "unit_shown_as": strip_links(rows.get("Unit", "GNOT (ugnot)")).replace("`", ""), "balance": rows.get("Balance", "?"), "spent_today": strip_bar(next((v for k, v in rows.items() if k.startswith("Spent today")), "?")),
            "per_payment": rows.get("Per payment", "?"), "payee_hold": strip_links(rows.get("Payee hold", "?")).replace(" · change", ""),
            "expires": rows.get("Expires", "?"),
            "payees": [{"name": n, "address": a, "usable": u} for n, a, u in payees],
            "waiting_for_owner": [strip_links(w) for w in waiting],
            "swaps_allowed": [{"buy_token": k, "max_slip_bps": int(v)} for k, v in
                              re.findall(r"^\| \S+ `(gno\.land/\S+)` \| (\d+) bps \([\d.]+%\) \|$", sec.get("Swaps the agent may order", ""), re.M)],
        }
        return res

    def ledger(self, limit):
        sec = sections(self.render())
        lines = [strip_links(ln[2:]) for ln in sec.get("Ledger", "").splitlines() if ln.startswith("- ")]
        return {"tab": int(self.c["BARTAB_TAB"]), "newest_first": lines[:limit]}

    def agent_address(self):
        """The tab's agent address: BARTAB_KEY when it is an address, else the Agent row of the tab page."""
        if ADDR_RE.fullmatch(self.c["BARTAB_KEY"]):
            return self.c["BARTAB_KEY"]
        m = re.search(r"^\| Agent \| `(g1[0-9a-z]{38})` \|$", self.render(), re.M)
        if not m:
            raise ToolError("could not read the tab's agent address from its page")
        return m.group(1)

    def check(self, to, amount):
        if not isinstance(to, str) or not ADDR_RE.fullmatch(to):
            raise ToolError("'to' must be a g1 address (bech32, 40 characters)")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1 or amount > 2 ** 63 - 1:
            raise ToolError("'amount' must be a positive integer")
        agent = self.agent_address()
        expr = f'{self.c["BARTAB_PKG"]}.Check({int(self.c["BARTAB_TAB"])}, "{agent}", "{to}", {amount})'
        rc, out = self._gnokey(["query", "vm/qeval", "-data", expr, "-remote", self.c["BARTAB_REMOTE"]], timeout=30)
        vals = re.findall(r'\("([a-z0-9-]*)" string\)', out)
        if rc != 0 or len(vals) != 2 or vals[0] not in ("allow", "hold", "deny"):
            raise ToolError("no answer from the realm's Check: " + last_line(out))
        kind, reason = vals
        res = {"answer": kind + (":" + reason if reason else ""), "would": {"allow": "WOULD_PAY", "hold": "WOULD_HOLD",
               "deny": "WOULD_REFUSE"}[kind], "reason": reason, "to": to, "amount": amount,
               "note": "Nothing was sent: this only asked the tab. The answer can change (payee holds run out, the daily cap resets)."}
        return res

    # ---- the one write
    def order(self, to, amount, memo, key):
        if not isinstance(to, str) or not ADDR_RE.fullmatch(to):
            raise ToolError("'to' must be a g1 address (bech32, 40 characters)")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1 or amount > 2 ** 63 - 1:
            raise ToolError("'amount_ugnot' must be a positive integer")
        memo = re.sub(r"[^\w .,:#/-]", "", str(memo))[:80]
        key = str(key)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", key):
            raise ToolError("'retry_key' must be 1-64 characters of letters, digits, _ . : -")
        now = time.monotonic()
        self.order_times = [t for t in self.order_times if now - t < 60]
        if len(self.order_times) >= self.c["RATE"]:
            raise ToolError(f"rate limit: at most {self.c['RATE']} orders a minute from this server")
        self.order_times.append(now)
        args = ["maketx", "call", "-pkgpath", self.c["BARTAB_PKG"], "-func", "Order",
                "-args", self.c["BARTAB_TAB"], "-args", to, "-args", str(amount), "-args", memo, "-args", key,
                "-gas-fee", self.c["GAS_FEE"], "-gas-wanted", self.c["GAS_WANTED"], "-broadcast",
                "-chainid", self.c["BARTAB_CHAINID"], "-remote", self.c["BARTAB_REMOTE"], self.c["BARTAB_KEY"]]
        rc, out = self._gnokey(args, password=True, timeout=120)
        m = re.search(r'^\("(.*)" string\)$', out, re.M)
        tx = re.search(r"TX HASH:\s*(\S+)", out)
        if not m:
            raise ToolError("the transaction failed before the realm decided (nothing was paid): " + last_line(out))
        return explain(m.group(1), tx.group(1) if tx else "")


    def _token_tab(self):
        st = self.status()
        unit = st.get("unit", "")
        if not TOKEN_RE.fullmatch(unit):
            raise ToolError("this tab holds GNOT: swaps need a token tab")
        return unit

    @staticmethod
    def _route(sell, buy, fee, via, via_fee):
        """The Gnoswap route string: one pool (sell:buy:fee), or two through `via` (sell:via:fee*POOL*via:buy:via_fee)."""
        if via in (None, ""):
            if via_fee not in (None, ""):
                raise ToolError("'via_fee_tier' needs 'via_token'")
            return f"{sell}:{buy}:{fee}"
        if not isinstance(via, str) or not TOKEN_RE.fullmatch(via) or via in (sell, buy):
            raise ToolError("'via_token' must be a third registry key, e.g. gno.land/r/gnoland/wugnot.wugnot")
        if via_fee in (None, ""):
            via_fee = fee
        if via_fee not in FEE_TIERS:
            raise ToolError("'via_fee_tier' must be 100, 500, 3000 or 10000")
        return f"{sell}:{via}:{fee}*POOL*{via}:{buy}:{via_fee}"

    def quote(self, buy, fee, amount, via=None, via_fee=None):
        if not isinstance(buy, str) or not TOKEN_RE.fullmatch(buy):
            raise ToolError("'buy_token' must be a registry key like gno.land/r/gnoswap/gns.GNS")
        if fee not in FEE_TIERS:
            raise ToolError("'fee_tier' must be 100, 500, 3000 or 10000")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1 or amount > 2 ** 63 - 1:
            raise ToolError("'amount_in' must be a positive integer")
        sell = self._token_tab()
        route = self._route(sell, buy, fee, via, via_fee)
        expr = f'{ROUTER}.DrySwapRoute("{sell}","{buy}","{amount}","EXACT_IN","{route}","100","1")'
        rc, out = self._gnokey(["query", "vm/qeval", "-data", expr, "-remote", self.c["BARTAB_REMOTE"]], timeout=30)
        vals = re.findall(r'\("(\d+)" string\)', out)
        if rc != 0 or len(vals) < 2:
            raise ToolError("no quote from the router: " + last_line(out))
        res = {"sell_token": sell, "buy_token": buy, "fee_tier": fee, "amount_in": int(vals[0]), "quote_out": int(vals[1])}
        if via:
            res["route"] = route
        return res

    def swap(self, buy, fee, amount, min_out, memo, key, via=None, via_fee=None):
        if not isinstance(buy, str) or not TOKEN_RE.fullmatch(buy):
            raise ToolError("'buy_token' must be a registry key like gno.land/r/gnoswap/gns.GNS")
        if fee not in FEE_TIERS:
            raise ToolError("'fee_tier' must be 100, 500, 3000 or 10000")
        for name, v in (("amount_in", amount), ("min_out", min_out)):
            if isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 2 ** 63 - 1:
                raise ToolError(f"'{name}' must be a positive integer")
        memo = re.sub(r"[^\w .,:#/-]", "", str(memo))[:40]
        route = self._route("SELL", buy, fee, via, via_fee)  # validate before the rate limit; the real sell token is read below
        key = str(key)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", key):
            raise ToolError("'retry_key' must be 1-64 characters of letters, digits, _ . : -")
        now = time.monotonic()
        self.order_times = [t for t in self.order_times if now - t < 60]
        if len(self.order_times) >= self.c["RATE"]:
            raise ToolError(f"rate limit: at most {self.c['RATE']} orders a minute from this server")
        self.order_times.append(now)
        if via:
            route = self._route(self._token_tab(), buy, fee, via, via_fee)
            call = ["-func", "SwapRouteOrder", "-args", self.c["BARTAB_TAB"], "-args", buy, "-args", route]
        else:
            call = ["-func", "SwapOrder", "-args", self.c["BARTAB_TAB"], "-args", buy, "-args", str(fee)]
        args = ["maketx", "call", "-pkgpath", self.c["BARTAB_PKG"], *call, "-args", str(amount), "-args", str(min_out),
                "-args", memo, "-args", key,
                "-gas-fee", self.c["SWAP_GAS_FEE"], "-gas-wanted", self.c["SWAP_GAS_WANTED"], "-broadcast",
                "-chainid", self.c["BARTAB_CHAINID"], "-remote", self.c["BARTAB_REMOTE"], self.c["BARTAB_KEY"]]
        rc, out = self._gnokey(args, password=True, timeout=120)
        m = re.search(r'^\("(.*)" string\)$', out, re.M)
        tx = re.search(r"TX HASH:\s*(\S+)", out)
        if not m:
            raise ToolError("the transaction failed before the realm decided, or the pool could not fill min_out (nothing moved): "
                            + last_line(out))
        res = explain(m.group(1), tx.group(1) if tx else "")
        if res.get("outcome") == "PAID":
            res["note"] = "Swapped. What was bought went to the tab's owner."
        return res


def explain(answer, tx):
    kind, _, rest = answer.partition(":")
    res = {"answer": answer, "tx": tx}
    if kind == "allow":
        res["outcome"] = "PAID"
    elif kind == "hold":
        hold_id, _, reason = rest.partition(":")
        res.update(outcome="HELD", hold_id=hold_id, reason=reason,
                   note="Not paid yet: the tab's owner must approve it. Do not resend it.")
    elif kind == "deny":
        res.update(outcome="REFUSED", reason=rest, note="Nothing was paid. This is the tab owner's rule; do not try to work around it.")
    else:
        res["outcome"] = "UNKNOWN"
    return res


def sections(page):
    out, name = {"": []}, ""
    for ln in page.splitlines():
        if ln.startswith("## "):
            name = ln[3:].split(" (")[0].strip()
            out[name] = []
        else:
            out.setdefault(name, []).append(ln)
    return {k: "\n".join(v) for k, v in out.items()}


def strip_links(s):
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s).strip()


def strip_bar(s):
    return re.sub(r"\s*`[^`]*`\s*$", "", s).strip()


def unit_key(unit_row):
    """The tab's token key from its Unit row ("GNS · `gno.land/r/gnoswap/gns.GNS` · 6 decimals"), or "GNOT (ugnot)"."""
    m = TOKEN_RE.search(unit_row or "")
    return m.group(0) if m else "GNOT (ugnot)"


def last_line(out):
    lines = [ln for ln in out.strip().splitlines() if ln.strip()]
    return (lines[-1] if lines else "no output")[:300]


# ---------- JSON-RPC over stdio

def handle(msg, bt):
    """Returns a response dict, or None for a notification."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "invalid request"}}
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if "id" not in msg:
        return None  # notification (e.g. notifications/initialized): no reply
    if not isinstance(params, dict):
        return err(mid, -32602, "params must be an object")
    if method == "initialize":
        want = params.get("protocolVersion")
        return ok(mid, {"protocolVersion": want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "bartab-mcp", "version": VERSION},
                        "instructions": "You spend from a Bar Tab: the realm, not you, decides what is paid. "
                                        "HELD means the owner must approve; REFUSED is final; reuse retry_key on retries."})
    if method == "ping":
        return ok(mid, {})
    if method == "tools/list":
        return ok(mid, {"tools": TOOLS})
    if method == "tools/call":
        name, a = params.get("name"), params.get("arguments") or {}
        if not isinstance(a, dict):
            return err(mid, -32602, "arguments must be an object")
        try:
            if name == "bartab_order":
                extra = set(a) - {"to", "amount_ugnot", "memo", "retry_key"}
                if extra:
                    raise ToolError("unknown arguments: " + ", ".join(sorted(extra)))
                res = bt.order(a.get("to"), a.get("amount_ugnot"), a.get("memo", ""), a.get("retry_key", ""))
            elif name == "bartab_check":
                extra = set(a) - {"to", "amount"}
                if extra:
                    raise ToolError("unknown arguments: " + ", ".join(sorted(extra)))
                res = bt.check(a.get("to"), a.get("amount"))
            elif name == "bartab_tab_status":
                res = bt.status()
            elif name == "bartab_ledger":
                lim = a.get("limit", 10)
                if isinstance(lim, bool) or not isinstance(lim, int) or not 1 <= lim <= 20:
                    raise ToolError("'limit' must be an integer from 1 to 20")
                res = bt.ledger(lim)
            elif name == "bartab_quote":
                extra = set(a) - {"buy_token", "fee_tier", "amount_in", "via_token", "via_fee_tier"}
                if extra:
                    raise ToolError("unknown arguments: " + ", ".join(sorted(extra)))
                res = bt.quote(a.get("buy_token"), a.get("fee_tier"), a.get("amount_in"), a.get("via_token"), a.get("via_fee_tier"))
            elif name == "bartab_swap":
                extra = set(a) - {"buy_token", "fee_tier", "amount_in", "min_out", "memo", "retry_key", "via_token", "via_fee_tier"}
                if extra:
                    raise ToolError("unknown arguments: " + ", ".join(sorted(extra)))
                res = bt.swap(a.get("buy_token"), a.get("fee_tier"), a.get("amount_in"), a.get("min_out"),
                              a.get("memo", ""), a.get("retry_key", ""), a.get("via_token"), a.get("via_fee_tier"))
            else:
                return err(mid, -32602, f"unknown tool: {str(name)[:64]}")
        except ToolError as e:
            return ok(mid, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        return ok(mid, {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                        "structuredContent": res, "isError": False})
    return err(mid, -32601, f"method not found: {method[:64]}")


def ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def err(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def serve(bt, inp=sys.stdin.buffer, outp=sys.stdout):
    while True:
        line = inp.readline(MAX_LINE + 1)
        if not line:
            return
        if len(line) > MAX_LINE:
            # drop the rest of an oversized line, then report it
            while line and not line.endswith(b"\n"):
                line = inp.readline(MAX_LINE)
            resp = err(None, -32600, "message too large")
        else:
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                resp = err(None, -32700, "parse error")
            else:
                resp = handle(msg, bt)
        if resp is not None:
            outp.write(json.dumps(resp, ensure_ascii=False) + "\n")
            outp.flush()


def main():
    try:
        cfg = load_config(os.environ)
    except (ConfigError, OSError) as e:
        print(f"bartab-mcp: config error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"bartab-mcp {VERSION}: tab {cfg['BARTAB_TAB']} on {cfg['BARTAB_PKG']} ({cfg['BARTAB_CHAINID']})", file=sys.stderr)
    serve(BarTab(cfg))


if __name__ == "__main__":
    main()
