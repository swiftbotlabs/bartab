"""An independent Python model of the Bar Tab realm (r/bartab), written from its documented behaviour: the README rule table,
the doc comments on each exported function, and the check order in the spendpolicy package comment. It is a whole-realm model
(tabs, owners and agents, payees and their hold times, the hold queue, idempotency keys, freeze, close and refunds, the ledger's
last line, and where every coin is), not a copy of the policy function.

What the model treats as the spec:
  - Order (agent only) returns "allow", "hold:<id>:<reason>" or "deny:<reason>" and never panics on a policy outcome.
    Checks, first hit wins: frozen, tab expired (now >= expiry), amount <= 0, not a payee, more than the balance, then the
    soft limits: payee address still on hold (now < usable), over the per-payment cap, over what is left of the UTC-day cap.
  - At most 20 orders wait for the owner per tab; an order that would be held past that is refused (too-many-pending).
  - The same non-empty idempotency key on the same tab returns the first answer and never pays twice.
  - Approve re-checks the hold against the tab as it is now with the soft limits lifted; a hard limit refuses it. Approve and
    Reject act only on a pending hold. An approved payment counts toward the day's total.
  - Freeze cancels every pending hold; Unfreeze does not bring them back. CloseTab refunds the balance to the owner,
    cancels pending holds and ends the tab; later orders are refused with "closed".
  - A new payee, or a new address for an existing payee, is usable without a hold only from now + hold seconds. Setting the
    same address again changes nothing. RemovePayee leaves holds in place; approving one then fails (not a payee).
  - Owner functions are owner-only; Order is agent-only; a failed call (panic) changes nothing, like a reverted transaction.

Render facts the digest reads (tab page): status open/frozen/closed, the spent-today row, the per-payment row, payees with
"now" or "on hold until <UTC time>", and the ids waiting for the owner.
"""
import datetime

I64 = 2**63 - 1
DAY = 86400
MAX_PENDING = 20
MAX_PAYEES = 32
MAX_TABS = 1000
MAX_MEMO = 64
MAX_IDEM = 64

# Address book shared with the Gno interpreter: index -> role (x00-x29 exist to fill a 32-payee list).
ADDR_NAMES = ["owner", "owner2", "agent", "agent2", "stranger", "brewery", "kitchen", "bard", "smith"] + [f"x{i:02d}" for i in range(30)]
INVALID = 99  # an invalid address
N_ADDR = len(ADDR_NAMES)


class Panic(Exception):
    pass


def gnot(u):
    whole, frac = divmod(u, 1_000_000)
    if frac == 0:
        return f"{whole} GNOT"
    return f"{whole}." + f"{frac:06d}".rstrip("0") + " GNOT"


def bar(v, cap):
    if cap <= 0:
        return ""
    n = min(v * 10 // cap, 10)
    return "`" + "█" * n + "░" * (10 - n) + "`"


def utc(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def valid_name(name):
    if not (1 <= len(name) <= 32):
        return "payee name must be 1-32 characters"
    if any(not (c.isascii() and (c.islower() or c.isdigit() or c in "-_")) for c in name):
        return "payee name may use a-z, 0-9, - and _ only"
    return ""


class Tab:
    def __init__(self, tid, owner, agent, per, daily, hold, expires, balance):
        self.id, self.owner, self.agent = tid, owner, agent
        self.per, self.daily, self.hold, self.expires = per, daily, hold, expires
        self.balance = balance
        self.spent, self.spent_day = 0, None   # total paid on UTC day spent_day
        self.frozen = self.closed = False
        self.payees = []                        # [name, addr, usable_at], in insertion order
        self.holds = {}                         # id -> dict(to, amount, status)
        self.next_hold = 1
        self.waiting = []                       # pending hold ids, oldest first
        self.answers = {}                       # idempotency key -> first answer
        self.last = ""                          # newest ledger line: "action decision amount"

    def payee_of(self, addr):
        for p in self.payees:
            if p[1] == addr:
                return p
        return None

    def spent_on(self, now):
        return self.spent if self.spent_day == now // DAY else 0

    def note(self, action, decision, amount):
        self.last = f"{action} {decision} {amount}"

    def hard_refusal(self, to, amount, now):
        if self.frozen:
            return "frozen"
        if self.expires > 0 and now >= self.expires:
            return "policy-expired"
        if amount <= 0:
            return "bad-amount"
        if self.payee_of(to) is None:
            return "unknown-payee"
        if amount > self.balance:
            return "insufficient-balance"
        if self.spent_on(now) + amount > I64:
            return "overflow"
        return None

    def soft_reason(self, to, amount, now):
        if now < self.payee_of(to)[2]:
            return "payee-hold"
        if amount > self.per:
            return "over-per-payment"
        if self.spent_on(now) + amount > self.daily:
            return "over-daily-cap"
        return None

    def pay(self, world, to, amount, now):
        self.spent = self.spent_on(now) + amount
        self.spent_day = now // DAY
        self.balance -= amount
        world.bank[to] += amount

    def cancel_waiting(self):
        for hid in self.waiting:
            self.holds[hid]["status"] = "cancelled"
        self.waiting = []


def check_caps(per, daily, hold, expires):
    if per < 0 or daily < 0 or hold < 0 or expires < 0:
        return "negative value"
    if per > daily:
        return "per-payment cap above daily cap"
    return ""


class World:
    """The realm plus the bank balances of the address book."""

    def __init__(self):
        self.tabs = []
        self.bank = [0] * N_ADDR

    def realm_coins(self):
        return sum(t.balance for t in self.tabs)

    def tab(self, tid):
        if tid < 1 or tid > len(self.tabs):
            raise Panic("no such tab")
        return self.tabs[tid - 1]

    def owned(self, caller, tid):
        t = self.tab(tid)
        if caller != t.owner:
            raise Panic("only the tab's owner can do this")
        if t.closed:
            raise Panic("tab is closed")
        return t

    # ---- calls. Each returns the call's answer; raising Panic means the call failed and nothing changed.

    def open_tab(self, caller, now, agent, per, daily, hold, expires, send):
        if send <= 0:
            raise Panic("send ugnot to fund the tab")
        if agent == INVALID:
            raise Panic("invalid agent address")
        if agent == caller:
            raise Panic("the agent must be a different address from the owner")
        if len(self.tabs) >= MAX_TABS:
            raise Panic("too many tabs")
        e = check_caps(per, daily, hold, expires)
        if e:
            raise Panic(e)
        t = Tab(len(self.tabs) + 1, caller, agent, per, daily, hold, expires, send)
        self.tabs.append(t)
        t.note("open", "ok", send)
        return f"id:{t.id}"

    def top_up(self, caller, now, tid, send):
        t = self.owned(caller, tid)
        if send <= 0:
            raise Panic("send ugnot to top up")
        t.balance += send
        t.note("topup", "ok", send)
        return "ok"

    def set_payee(self, caller, now, tid, name, addr):
        t = self.owned(caller, tid)
        e = valid_name(name)
        if e:
            raise Panic(e)
        if addr == INVALID:
            raise Panic("invalid payee address")
        usable = now + t.hold
        for p in t.payees:
            if p[0] == name:
                if p[1] == addr:
                    return "ok"  # same address: nothing changes, the hold time stays
                if t.payee_of(addr) is not None:
                    raise Panic("address already belongs to another payee")
                p[1], p[2] = addr, usable
                t.note("payee", "changed", 0)
                return "ok"
        if len(t.payees) + 1 > MAX_PAYEES:
            raise Panic(f"more than {MAX_PAYEES} payees")
        if t.payee_of(addr) is not None:
            raise Panic(f"duplicate payee address @{addr}")
        t.payees.append([name, addr, usable])
        t.note("payee", "added", 0)
        return "ok"

    def remove_payee(self, caller, now, tid, name):
        t = self.owned(caller, tid)
        for i, p in enumerate(t.payees):
            if p[0] == name:
                del t.payees[i]
                t.note("payee", "removed", 0)
                return "ok"
        raise Panic("no such payee")

    def set_caps(self, caller, now, tid, per, daily):
        t = self.owned(caller, tid)
        e = check_caps(per, daily, t.hold, t.expires)
        if e:
            raise Panic(e)
        t.per, t.daily = per, daily
        t.note("caps", "ok", 0)
        return "ok"

    def _pending(self, t, hid):
        if hid not in t.holds:
            raise Panic("no such hold")
        h = t.holds[hid]
        if h["status"] != "pending":
            raise Panic("hold is " + h["status"])
        return h

    def approve(self, caller, now, tid, hid):
        t = self.owned(caller, tid)
        h = self._pending(t, hid)
        t.waiting.remove(hid)
        r = t.hard_refusal(h["to"], h["amount"], now)
        if r:
            h["status"] = "refused:" + r
            t.note("approve", "deny:" + r, h["amount"])
            return "deny:" + r
        t.pay(self, h["to"], h["amount"], now)
        h["status"] = "paid"
        t.note("approve", "allow", h["amount"])
        return "allow"

    def reject(self, caller, now, tid, hid):
        t = self.owned(caller, tid)
        h = self._pending(t, hid)
        t.waiting.remove(hid)
        h["status"] = "rejected"
        t.note("reject", "rejected", h["amount"])
        return "ok"

    def freeze(self, caller, now, tid):
        t = self.owned(caller, tid)
        if not t.frozen:
            t.frozen = True
            t.cancel_waiting()
            t.note("freeze", "frozen", 0)
        return "ok"

    def unfreeze(self, caller, now, tid):
        t = self.owned(caller, tid)
        if t.frozen:
            t.frozen = False
            t.note("unfreeze", "ok", 0)
        return "ok"

    def close_tab(self, caller, now, tid):
        t = self.owned(caller, tid)
        left = t.balance
        t.balance = 0
        t.frozen = t.closed = True
        t.cancel_waiting()
        self.bank[t.owner] += left
        t.note("close", "closed", left)
        return "ok"

    def order(self, caller, now, tid, to, amount, memo_len, key):
        t = self.tab(tid)
        if caller != t.agent:
            raise Panic("only the tab's agent can order")
        if memo_len > MAX_MEMO or len(key) > MAX_IDEM:
            raise Panic("memo or idemKey too long")
        if key and key in t.answers:
            return t.answers[key]
        ans = self._decide(t, to, amount, now)
        if key:
            t.answers[key] = ans
        return ans

    def _decide(self, t, to, amount, now):
        if t.closed:
            # FINDING 1 of the first run (5 Dec): the realm answered an order on a CLOSED tab with "deny:closed" but wrote
            # nothing, although the README says every decision, refusals included, is written to the ledger. Fixed in the
            # realm (filetest z12); the model now holds the realm to the README with no exception.
            t.note("order", "deny:closed", amount)
            return "deny:closed"
        r = t.hard_refusal(to, amount, now)
        if r:
            t.note("order", "deny:" + r, amount)
            return "deny:" + r
        soft = t.soft_reason(to, amount, now)
        if soft is None:
            t.pay(self, to, amount, now)
            t.note("order", "allow", amount)
            return "allow"
        if len(t.waiting) >= MAX_PENDING:
            t.note("order", "deny:too-many-pending", amount)
            return "deny:too-many-pending"
        hid = t.next_hold
        t.next_hold += 1
        t.holds[hid] = {"to": to, "amount": amount, "status": "pending"}
        t.waiting.append(hid)
        t.note("order", "hold:" + soft, amount)
        return f"hold:{hid}:{soft}"

    # ---- what the Gno side reads back after every call

    def digest(self, focus, now):
        out = [f"R={self.realm_coins()}", f"N={len(self.tabs)}", "A=" + ",".join(map(str, self.bank))]
        for tid in focus:
            t = self.tabs[tid - 1]
            status = "closed" if t.closed else ("frozen" if t.frozen else "open")
            spent = t.spent if t.spent_day == now // DAY else 0
            payees = ";".join(f"{n}@{a}=" + ("now" if u <= now else "on hold until " + utc(u)) for n, a, u in t.payees)
            out.append(f"T{t.id}:{status}:b={t.balance}:{gnot(spent)} of {gnot(t.daily)} {bar(spent, t.daily)}"
                       f":up to {gnot(t.per)} without approval:P[{payees}]:W{len(t.waiting)}{t.waiting}:L={t.last}")
        return "\n".join(out)


def apply(world, op):
    """Run one op (a tuple from the generator) on the model. Returns the answer string ("panic:<msg>" on failure).
    A failed call leaves the model exactly as it was, so state is snapshotted and restored."""
    import copy
    fn, actor, now, args = op[0], op[1], op[2], op[3:]
    calls = {"O": world.open_tab, "U": world.top_up, "P": world.set_payee, "X": world.remove_payee, "C": world.set_caps,
             "R": world.order, "A": world.approve, "J": world.reject, "F": world.freeze, "G": world.unfreeze,
             "Z": world.close_tab}
    snap = copy.deepcopy((world.tabs, world.bank))
    try:
        return calls[fn](actor, now, *args)
    except Panic as e:
        world.tabs, world.bank = snap
        return "panic:" + str(e)
