#!/usr/bin/env python3
"""Mutation testing for Bar Tab: break one rule at a time in a scratch copy, run the tests, and record whether a test caught it.
A mutant that SURVIVES means a rule no test pins. Writes docs/MUTATION.md.
  GNO=/path/to/gno GNOROOT=/path/to/gnoroot python3 scripts/mutate.py"""
import os, shutil, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GNO = os.environ.get("GNO", "gno")
SP, RT = "p/spendpolicy/spendpolicy.gno", "r/bartab/bartab.gno"
MUTANTS = [  # (id, rule, file, original, mutated)
    ("M01", "a frozen tab refuses everything", SP, "if s.Frozen {", "if false && s.Frozen {"),
    ("M02", "the tab expires at ExpiresAt (boundary)", SP, "r.Now >= p.ExpiresAt", "r.Now > p.ExpiresAt"),
    ("M03", "a session key's expiry is enforced", SP, "if r.SessionExpiresAt > 0 && r.Now >= r.SessionExpiresAt {", "if false {"),
    ("M04", "zero or negative amounts are refused", SP, "if r.Amount <= 0 {", "if r.Amount < 0 {"),
    ("M05", "only allowlisted payees can be paid", SP, "if !ok {\n\t\treturn Decision{Deny, ReasonUnknownPayee}", "if false {\n\t\treturn Decision{Deny, ReasonUnknownPayee}"),
    ("M06", "never pay more than the balance (boundary)", SP, "if r.Amount > s.Balance {", "if r.Amount > s.Balance+1 {"),
    ("M07", "daily totals can't overflow", SP, "if !ok || spent < 0 {", "if false {"),
    ("M08", "an approval never lifts a hard limit", SP, "\tif s.Frozen {", "\tif r.OwnerApproved {\n\t\treturn Decision{Allow, \"\"}\n\t}\n\tif s.Frozen {"),
    ("M09", "a new payee waits out its hold (boundary)", SP, "if r.Now < payee.UsableAt {", "if r.Now < payee.UsableAt-1 {"),
    ("M10", "per-payment cap (boundary)", SP, "if r.Amount > p.PerPayment {", "if r.Amount > p.PerPayment+1 {"),
    ("M11", "daily cap (boundary)", SP, "if after > p.DailyCap {", "if after > p.DailyCap+1 {"),
    ("M12", "the daily total resets on a new UTC day", SP, "\ts.SpentDay = DayOf(now)\n", "\n"),
    ("M13", "Record refuses a payment larger than the balance", SP, "if amount <= 0 || amount > s.Balance {", "if amount <= 0 {"),
    ("M14", "a policy can't have a per-payment cap above the daily cap", SP, "if p.PerPayment > p.DailyCap {", "if false {"),
    ("M15", "only the tab's agent can order", RT, "if caller != t.Agent {", "if false {"),
    ("M16", "only the tab's owner can manage it", RT, "if cur.Previous().Address() != t.Owner {", "if false {"),
    ("M17", "a retry with the same key never pays twice", RT, "if prev, ok := t.Idem[idemKey]; ok {", "if prev, ok := t.Idem[idemKey]; ok && false {"),
    ("M18", "approving an old hold re-checks it against the tab as it is now", RT,
     "d := sp.Check(t.Policy, t.State, sp.Request{To: h.To, Amount: h.Amount, Now: now(), OwnerApproved: true})",
     "d := sp.Decision{Kind: sp.Allow}"),
    ("M19", "freeze cancels every pending hold", RT, "\t\tt.Holds[id-1].Status = \"cancelled\"\n", "\t\t_ = id\n"),
    ("M20", "an approval pays only a pending hold (no double approve)", RT, "\t\tpanic(\"hold is \" + h.Status)", "\t\t_ = h.Status"),
    ("M21", "an order on a closed tab is written to the ledger too", RT,
     "\t\tt.log(caller, \"order\", amount, to, \"deny:closed\", memo)\n", "\n"),
    ("M22", "an order on a closed tab counts as cut off", RT, "\t\tt.CutOff++\n\t\tt.log(caller, \"order\", amount, to, \"deny:closed\"",
     "\t\tt.log(caller, \"order\", amount, to, \"deny:closed\""),
    ("M23", "a swap buys only a token on the tab's swap list", RT, "slip, ok := t.SwapOuts[outToken]\n\tif !ok {",
     "slip, ok := t.SwapOuts[outToken]\n\tif false && !ok {"),
    ("M24", "a swap's minimum may not be under the router's quote minus the owner's slippage limit", RT,
     "if minOut < quote/10000*", "if false && minOut < quote/10000*"),
    ("M25", "a swap the pool can't fill is refused and recorded, not reverted", RT, "if minOut > quote {", "if false {"),
    ("M26", "what a swap buys goes to the owner, never the agent", RT,
     "grc20reg.Transfer(0, cur, outToken, t.Owner, got)", "grc20reg.Transfer(0, cur, outToken, t.Agent, got)"),
    ("M27", "a swap counts against the balance and the daily cap", RT,
     "\tt.State = sp.Record(t.State, spent, now())\n", "\n"),
    ("M28", "a plain order can't pay the router (it would just lose the tokens)", RT, "if to == routerAddr && !t.Closed {", "if false {"),
    ("M29", "approving a held swap re-checks the swap list and the quote", RT,
     "if g := t.swapGuard(h.OutToken, h.Route, h.Amount, h.MinOut); g != \"\" {", "if g := \"\"; g != \"\" {"),
    ("M30", "only the tab's agent can order a swap", RT, "if t.Agent != caller {", "if false {"),
    ("M31", "a swap retry with the same key never swaps twice", RT, "if prev, seen := t.Idem[idemKey]; seen {",
     "if prev, seen := t.Idem[idemKey]; seen && false {"),
    ("M32", "a swap route starts at the tab's own token", RT, "(i == 0 && p[0] != in) ||", "(false && i == 0) ||"),
    ("M33", "a swap route ends at the token bought (the one on the swap list)", RT, "if h[len(h)-1][1] != out {", "if false {"),
    ("M34", "each pool of a route feeds the next", RT, "(i > 0 && p[0] != h[i-1][1])", "(false && i > 0)"),
    ("M35", "a route has at most 3 pools", RT, "if len(segs) > maxHops {", "if false {"),
    ("M36", "a multi-pool route runs through the router's multi-pool swap", RT, "if singleFee(path) != 0 {", "if true {"),
    ("M37", "the payee hold is at most 30 days", RT, "if secs < 0 || secs > maxHoldSec {", "if secs < 0 {"),
    ("M38", "TabInfo escapes quotes in strings from the chain", "r/bartab/render.gno", "case c == '\"' || c == '\\\\':", "case false:"),
    ("M39", "Check answers deny:not-tab-agent to anyone but the tab's agent", RT, "if agent != t.Agent {", "if false {"),
    ("M40", "Check never tells an agent it may pay the router", RT, "if payee == routerAddr && !t.Closed {", "if false {"),
    ("M41", "Check answers deny:too-many-pending when the hold queue is full", RT,
     "if d.Kind == sp.Hold && queueFull(t) {", "if false {"),
    ("M42", "Paused reads the owner's Freeze switch", RT, "return tabs[tabID-1].State.Frozen", "return false"),
]

def run_tests(d):
    """'pass', 'fail' (a test failed: the mutant is killed) or 'broken' (the mutant didn't build: it proves nothing)."""
    p = subprocess.run([GNO, "test", "-v", "./p/...", "./r/..."], cwd=d, capture_output=True, text=True, timeout=600)
    out = p.stdout + p.stderr
    if p.returncode == 0: return "pass"
    return "fail" if ("--- FAIL" in out) else "broken"

def main():
    with tempfile.TemporaryDirectory() as base:
        clean = os.path.join(base, "clean"); shutil.copytree(ROOT, clean, ignore=shutil.ignore_patterns(".git", "docs"))
        if run_tests(clean) != "pass":
            sys.exit("the unmutated code fails its tests: fix that first")
        rows = []
        only = [m for m in os.environ.get("MUTANTS_ONLY", "").split(",") if m]  # spot check: run these, write no report
        for mid, rule, f, a, b in MUTANTS:
            if only and mid not in only:
                continue
            d = os.path.join(base, mid); shutil.copytree(clean, d)
            src = open(os.path.join(d, f)).read()
            if src.count(a) != 1:
                sys.exit(f"{mid}: anchor found {src.count(a)} times in {f}: update the mutant")
            open(os.path.join(d, f), "w").write(src.replace(a, b))
            t0 = time.time(); res = run_tests(d)
            rows.append((mid, rule, f, {"pass": "SURVIVED", "fail": "killed", "broken": "DID NOT BUILD"}[res], time.time() - t0))
            print(mid, rows[-1][3], rule, flush=True)
            shutil.rmtree(d)
    killed = sum(1 for r in rows if r[3] == "killed")
    if os.environ.get("MUTANTS_ONLY"):
        print(f"spot check: {killed} of {len(rows)} killed (docs/MUTATION.md not written)")
        sys.exit(0 if killed == len(rows) else 1)
    with open(os.path.join(ROOT, "docs", "MUTATION.md"), "w") as out:
        out.write(f"# Mutation run\n\n`python3 scripts/mutate.py` breaks one rule at a time in a scratch copy and runs `gno test ./p/... ./r/...`.\n"
                  f"A **killed** mutant means a test caught the broken rule. Result: **{killed} of {len(rows)} killed**.\n\n"
                  "| id | rule broken | file | result |\n| --- | --- | --- | --- |\n")
        for mid, rule, f, res, _ in rows:
            out.write(f"| {mid} | {rule} | `{f}` | {res} |\n")
    sys.exit(0 if killed == len(rows) else 1)

if __name__ == "__main__":
    main()
