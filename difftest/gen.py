#!/usr/bin/env python3
"""Generate random Bar Tab call sequences, answer them with the Python model, and write Gno filetests that replay them on
the real realm and compare every answer and state digest.

  python3 difftest/gen.py --seed 20261205 --n 1000 --chunks 10 --out r/bartab/filetests

Each chunk is one filetest with a fresh realm; its sequences run one after another in it (block time only moves forward), so
older tabs stay around and stray calls to them, or to tabs that don't exist, are part of the test. A sequence opens 1-3 tabs
and makes 8-30 calls. Arguments aim at the edges on purpose: amounts exactly at the per-payment cap, at what is left of the
day, at the balance, one over each; block times exactly at a payee's usable time, at UTC midnight, at the tab's expiry, one
second before each; caps of 0 and near 2^63; a flood of held orders past the 20-order queue; 33 payees; owners, agents and
strangers calling each other's functions; bad names, invalid addresses, too-long memos and retry keys.
"""
import argparse, hashlib, os, random, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model as M

T0 = 1_764_158_400  # 2025-11-26 12:00 UTC
HUGE = 2**62        # big coin amounts stay below this so the harness never mints past int64 in one chunk
NAMES = ["brewery", "kitchen", "bard", "smith", "inn", "keg_2", "a", "x" * 32]
BAD_NAMES = ["", "Brewery", "bar tab", "x" * 33, "café"]
KEYS = ["k1", "k2", "k3", "order-42"]


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.now = T0

    def amount(self, t, now):
        """An order amount aimed at an edge of tab t at time now (t may be None)."""
        r = self.r
        if t is None:
            return r.choice([0, 1, 5, 100])
        left = t.daily - t.spent_on(now)
        fits = r.randint(1, max(1, min(t.per, left, t.balance)))  # inside every limit
        picks = [t.per, t.per + 1, t.per - 1, left, left + 1, t.balance, t.balance + 1, 0, -1, 1, r.randint(1, 3000),
                 r.randint(1, max(1, t.balance)), M.I64, fits, fits, fits, fits]
        v = r.choice(picks)
        return max(min(v, M.I64), -(2**63))

    def caps(self):
        r = self.r
        kind = r.random()
        if kind < 0.55:
            per = r.randint(0, 400)
            return per, per + r.choice([0, 0, r.randint(1, 1500)])
        if kind < 0.65:
            return 0, 0
        if kind < 0.75:
            return M.I64 - 1, M.I64
        if kind < 0.85:
            return r.choice([M.I64, 10**15]), M.I64
        if kind < 0.93:
            per = r.randint(1, 500)
            return per, per - 1  # per-payment above daily: refused
        return r.choice([-1, 5]), r.choice([-1, 10])

    def advance(self, w, focus):
        """Move block time to an edge: same block, +1 s, a payee's usable time (or 1 s before), the next UTC midnight
        (or 1 s before), a tab's expiry (or 1 s before), or a random jump."""
        r = self.r
        targets = []
        for tid in focus:
            t = w.tabs[tid - 1]
            targets += [p[2] for p in t.payees]
            if t.expires:
                targets.append(t.expires)
        midnight = (self.now // M.DAY + 1) * M.DAY
        targets.append(midnight)
        c = r.random()
        if c < 0.25:
            pass
        elif c < 0.4:
            self.now += 1
        elif c < 0.7:
            future = [x for x in targets if x >= self.now]
            if future:
                self.now = max(self.now, r.choice(future) - r.choice([0, 0, 1]))
        else:
            self.now += r.choice([r.randint(2, 600), r.randint(600, 40_000), r.randint(600, 40_000), r.randint(40_000, 200_000)])
        return self.now

    def call(self, w, live, style):
        r = self.r
        now = self.advance(w, [t.id for t in live])
        if not live or r.random() < 0.04:
            # stray: a tab that doesn't exist, an older sequence's tab, or another OpenTab
            choice = r.random()
            if choice < 0.4:
                return ("R", r.choice([2, 3]), now, r.choice([0, len(w.tabs) + 1, len(w.tabs) + 50]), 5, 10, 0, "")
            if choice < 0.7 and w.tabs:
                tid = r.randint(1, len(w.tabs))
                t = w.tabs[tid - 1]
                return ("R", t.agent, now, tid, r.choice([5, 6, 7, 8]), self.amount(t, now), 0, "")
            return self.open_again(now)
        t = r.choice(live)
        owner_ok = r.random() > 0.08
        caller = t.owner if owner_ok else r.choice([t.agent, 4, 1 - t.owner if t.owner in (0, 1) else 0])
        agent_ok = r.random() > 0.06
        agent = t.agent if agent_ok else r.choice([t.owner, 4, 5 - t.agent if t.agent in (2, 3) else 2])
        c = r.random()
        if style < 0.08 and r.random() < 0.85 and t.payees:
            # flood: orders that will be held (a payee still on hold, or one over the per-payment cap), to fill the queue
            waiting_payee = [p[1] for p in t.payees if p[2] > now]
            if waiting_payee:
                return ("R", agent, now, t.id, r.choice(waiting_payee), 1, 0, "")
            return ("R", agent, now, t.id, r.choice(t.payees)[1], min(t.per + 1, M.I64), 0, "")
        if style > 0.92 and r.random() < 0.7:
            c = 0.0  # payee burst
        if 0.62 <= c < 0.86 and not t.waiting and r.random() < 0.7:
            c = 0.3  # nothing waits: mostly order instead of approving nothing
        if c < 0.15:
            if r.random() < 0.08:
                name = r.choice(BAD_NAMES)
            elif style > 0.92 or (r.random() < 0.06 and len(t.payees) >= 3):
                # fill the list toward its 32-payee limit, and past it
                used = {p[1] for p in t.payees}
                free = [a for a in range(9, 9 + 30) if a not in used]
                to = r.choice(free) if free and r.random() < 0.9 else r.randrange(9, 9 + 30)
                return ("P", caller, now, t.id, "p" + str(len(t.payees)), to)
            else:
                name = r.choice(NAMES)
            to = r.choice([5, 5, 6, 7, 8, 4, 2, 0, M.INVALID] if r.random() < 0.2 else [5, 6, 7, 8])
            return ("P", caller, now, t.id, name, to)
        if c < 0.19:
            name = r.choice([p[0] for p in t.payees] + ["nobody"]) if t.payees else "nobody"
            return ("X", caller, now, t.id, name)
        if c < 0.23:
            per, daily = self.caps()
            return ("C", caller, now, t.id, per, daily)
        if c < 0.27:
            send = r.choice([r.randint(1, 3000), 0, 10**12])
            return ("U", caller, now, t.id, send)
        if 0.27 <= c < 0.62:
            pay = [p[1] for p in t.payees]
            to = r.choice(pay) if pay and r.random() < 0.85 else r.choice([4, 5, 6, 7, 8, t.owner, M.INVALID])
            memo = r.choice([0, 0, 12, 64, 65]) if r.random() < 0.1 else r.choice([0, 3, 20])
            key = r.choice(KEYS) if r.random() < 0.3 else ""
            if r.random() < 0.02:
                key = "k" * 65
            return ("R", agent, now, t.id, to, self.amount(t, now), memo, key)
        if c < 0.78:
            hid = r.choice(t.waiting) if t.waiting and r.random() < 0.9 else r.choice([0, t.next_hold, t.next_hold - 1, 1])
            return ("A", caller, now, t.id, hid)
        if c < 0.86:
            hid = r.choice(t.waiting) if t.waiting and r.random() < 0.8 else r.choice([0, t.next_hold, 1])
            return ("J", caller, now, t.id, hid)
        if c < 0.92:
            return ("F", caller, now, t.id)
        if c < 0.985:
            return ("G", caller, now, t.id)
        return ("Z", caller, now, t.id)

    def open_again(self, now):
        r = self.r
        per, daily = self.caps()
        return ("O", r.choice([0, 1]), now, r.choice([2, 3]), per, daily, r.choice([0, 60]), 0, r.choice([0, 100, 1000]))


def enc(op):
    out = []
    for x in op:
        s = str(x)
        out.append("~" if s == "" else s)
    return ",".join(out)


def build(seed, n, chunks):
    """Returns a list of chunks: (ops, expected, calls, digests) with expected = "<hash>|<answer>"."""
    g = Gen(seed)
    per_chunk = [n // chunks + (1 if i < n % chunks else 0) for i in range(chunks)]
    result = []
    for count in per_chunk:
        w = M.World()
        ops, exp, digests, calls = [], [], [], 0
        for _ in range(count):
            ops.append("S")
            exp.append("")
            digests.append("")
            for op, ans, foc in g.run_sequence(w):
                d = w.digest(foc, op[2])
                ops.append(enc(op))
                exp.append(hashlib.sha256(d.encode()).hexdigest()[:16] + "|" + ans)
                digests.append(d)
                calls += 1
        result.append((ops, exp, calls, digests, count))
    return result


def _run_sequence(self, w):
    """Generate one sequence and answer each call with the model as it goes; yields (op, answer, focus)."""
    r = self.r
    focus = []
    style = r.random()
    first = True
    for _ in range(r.choice([1, 1, 1, 2, 2, 3])):
        self.advance(w, focus)
        op = self._open(first)
        first = False
        ans = M.apply(w, op)
        if ans.startswith("id:"):
            focus.append(int(ans[3:]))
        yield op, ans, list(focus)
    # most tabs get their payees first, as an owner would
    for tid in list(focus):
        t = w.tabs[tid - 1]
        if r.random() < 0.85:
            for name, to in r.sample(list(zip(NAMES[:4], [5, 6, 7, 8])), r.randint(1, 3)):
                op = ("P", t.owner, self.now, tid, name, to)
                yield op, M.apply(w, op), list(focus)
            if t.hold > 0 and r.random() < 0.6:
                self.now += t.hold - r.choice([0, 0, 1])  # land exactly on (or 1 s before) the payees' usable time
    if style > 0.92 and focus:
        # a payee burst: fill one tab's list to its 32-payee limit and try past it
        t = w.tabs[focus[0] - 1]
        for i in range(34):
            used = {p[1] for p in t.payees}
            free = [a for a in range(9, 9 + 30) if a not in used] or [9]
            op = ("P", t.owner, self.advance(w, focus), t.id, f"p{i}", free[0])
            yield op, M.apply(w, op), list(focus)
    n = r.randint(8, 30)
    if style < 0.08:
        n = 45
    for _ in range(n):
        live = [w.tabs[x - 1] for x in focus]
        op = self.call(w, live, style)
        ans = M.apply(w, op)
        if ans.startswith("id:"):
            focus.append(int(ans[3:]))
        yield op, ans, list(focus)


def _open(self, first):
    r = self.r
    owner = r.choice([0, 0, 1])
    agent = r.choice([2, 2, 3]) if r.random() > 0.06 else r.choice([owner, M.INVALID])
    per, daily = self.caps()
    hold = r.choice([0, 0, 1, 60, 3600, r.randint(1, 100_000)])
    if r.random() < 0.03:
        hold = -5
    exp = 0
    e = r.random()
    if e < 0.1:
        exp = self.now + r.choice([30, 3600, 90_000, 400_000])
    elif e < 0.13:
        exp = max(1, self.now - 10)
    elif e < 0.15:
        exp = -1
    send = r.choice([r.randint(1, 2000), r.randint(1, 2000), r.randint(1, 50), 10**12, 0, HUGE // 64])
    return ("O", owner, self.now, agent, per, daily, hold, exp, send)


Gen.run_sequence = _run_sequence
Gen._open = _open


def write(chunks, seed, n, out_dir, prefix):
    here = os.path.dirname(os.path.abspath(__file__))
    tpl = open(os.path.join(here, "template.gno")).read()
    paths = []
    for i, (ops, exp, calls, _d, count) in enumerate(chunks):
        name = f"{prefix}{i:02d}"
        data = "var names = []string{" + ", ".join(f'"{x}"' for x in M.ADDR_NAMES) + "}\n\nvar ops = []string{\n" + "".join(f'\t"{o}",\n' for o in ops) + "}\n\nvar exp = []string{\n" + \
               "".join(f'\t"{e}",\n' for e in exp) + "}\n\n"
        src = (tpl.replace("__ARGS__", f"--seed {seed} --n {n} --chunks {len(chunks)} (chunk {i})")
               .replace("__CHUNK__", name).replace("__SEQS__", str(count)).replace("__CALLS__", str(calls))
               .replace("__DATA__\n", data))
        p = os.path.join(out_dir, f"{name}_filetest.gno")
        open(p, "w").write(src)
        paths.append(p)
    return paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261205)
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--chunks", type=int, default=10)
    ap.add_argument("--out", required=True)
    ap.add_argument("--prefix", default="zd_diff_")
    a = ap.parse_args()
    if a.n < 1 or a.chunks < 1 or a.chunks > a.n or a.n > 100_000:
        sys.exit("bad --n/--chunks")
    ch = build(a.seed, a.n, a.chunks)
    for p in write(ch, a.seed, a.n, a.out, a.prefix):
        print(p)


if __name__ == "__main__":
    main()
