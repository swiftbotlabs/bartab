#!/usr/bin/env python3
"""One command for the realm-level differential test.

  python3 difftest/run.py [--seed 20261205] [--n 1000] [--chunks 10] [--plant all|none|<id>]

Copies the repo to a scratch directory, generates N random call sequences with difftest/gen.py (answers from the independent
Python model, difftest/model.py), writes them as filetests into the copy and runs `gno test ./r/bartab` there. Prints the
counts: sequences, calls, mismatches (must be 0). Then, for each planted bug, runs the same sequences against a copy of the
realm with that one bug in it; every planted bug must be caught (a mismatch), or the run fails.

Exit code 0 only if the clean realm matches the model on every call AND every planted bug is caught.
Needs a gno binary: GNO=/path/to/gno (default `gno`) and, if it needs one, GNOROOT.
"""
import argparse, collections, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gen  # noqa: E402

GNO = os.environ.get("GNO", "gno")
SP, RT = "p/spendpolicy/spendpolicy.gno", "r/bartab/bartab.gno"

# Planted bugs (id, what breaks, file, original, planted). Each must be caught by the differential run.
PLANTS = [
    ("B1", "per-payment cap off by one", SP, "if r.Amount > p.PerPayment {", "if r.Amount > p.PerPayment+1 {"),
    ("B2", "the 20-order queue lets a 21st wait", RT, "return len(t.Pending) >= maxPending", "return len(t.Pending) > maxPending"),
    ("B3", "an approved payment doesn't count toward the day", RT,
     "\tt.State = sp.Record(t.State, h.Amount, now())\n\th.Status = \"paid\"",
     "\tt.State.Balance -= h.Amount\n\th.Status = \"paid\""),
    ("B4", "Unfreeze brings cancelled holds back", RT,
     "\tt.State.Frozen = false\n", "\tt.State.Frozen = false\n\tfor _, h := range t.Holds {\n\t\tif h.Status == \"cancelled\" {\n\t\t\th.Status = \"pending\"\n\t\t\tt.Pending = append(t.Pending, h.ID)\n\t\t}\n\t}\n"),
    ("B5", "CloseTab refunds one ugnot short", RT, "\tleft := t.State.Balance\n", "\tleft := t.State.Balance\n\tif left > 0 {\n\t\tleft--\n\t}\n"),
    ("B6", "a payee's hold ends one second early", SP, "if r.Now < payee.UsableAt {", "if r.Now < payee.UsableAt-1 {"),
    ("B7", "an order on a closed tab is not written to the ledger (the v1/v2 behaviour)", RT,
     "\t\tt.log(caller, \"order\", amount, to, \"deny:closed\", memo)\n", "\n"),
]


def run_gno(work):
    p = subprocess.run([GNO, "test", "-v", "./r/bartab"], cwd=work, capture_output=True, text=True, timeout=1800)
    return p.returncode, p.stdout + p.stderr


def copy_repo(dst):
    shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(".git", "docs", "__pycache__"))
    for f in os.listdir(os.path.join(dst, "r/bartab/filetests")):
        if f.startswith("zd_diff_"):
            os.remove(os.path.join(dst, "r/bartab/filetests", f))


def mismatch_of(out):
    m = re.search(r"MISMATCH at op (\d+) \(sequence (\d+)\): (.*)\nrealm answer: (.*)\nmodel answer: (.*)\n", out)
    return m


def run_once(work, chunks, seed, n):
    """Write the chunk filetests, run gno test. Returns (ok_chunks, calls_ok, first_mismatch_text or None, raw)."""
    gen.write(chunks, seed, n, os.path.join(work, "r/bartab/filetests"), "zd_diff_")
    rc, out = run_gno(work)
    passed = re.findall(r"--- PASS: \./r/bartab/zd_diff_(\d+)_filetest\.gno", out)
    failed = re.findall(r"--- FAIL: \./r/bartab/(\S+)_filetest\.gno", out)
    return rc, passed, failed, out


def explain(out, chunks):
    """Turn the first MISMATCH into a short report, with the model's view of the same call."""
    fm = re.search(r"--- FAIL: \./r/bartab/zd_diff_(\d+)_filetest\.gno", out)
    m = mismatch_of(out)
    if not (fm and m):
        return "no MISMATCH line (a build error or an unexpected panic?):\n" + out[-3000:]
    ci, k = int(fm.group(1)), int(m.group(1))
    ops, exp, _calls, digests, _count = chunks[ci]
    rs = re.search(r"realm state:\n(.*?)\nEND", out, re.S)
    realm_state = rs.group(1) if rs else "?"
    diff = [f"    realm: {a}\n    model: {b}" for a, b in zip(realm_state.split("\n"), digests[k].split("\n")) if a != b]
    return (f"chunk {ci} sequence {m.group(2)} op {k}: {m.group(3)}\n  realm answer: {m.group(4)}\n  model answer: {m.group(5)}\n"
            + ("  state differs:\n" + "\n".join(diff) if diff else "  state: same"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20261205)
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--chunks", type=int, default=10)
    ap.add_argument("--plant", default="all", help="all, none, or one id (B1..B6)")
    ap.add_argument("--keep", help="keep the scratch copy in this directory")
    a = ap.parse_args()
    if not (1 <= a.chunks <= a.n <= 100_000):
        sys.exit("bad --n/--chunks")
    chunks = gen.build(a.seed, a.n, a.chunks)
    calls = sum(c[2] for c in chunks)
    seqs = sum(c[4] for c in chunks)
    answers = collections.Counter()
    for c in chunks:
        for e in c[1]:
            if e:
                ans = e.split("|", 1)[1]
                answers["panic" if ans.startswith("panic") else "id" if ans.startswith("id:") else re.sub(r"^hold:\d+:", "hold:", ans)] += 1
    base = a.keep or tempfile.mkdtemp(prefix="bartab-difftest-", dir=os.environ.get("DIFFTEST_TMP"))
    ok = True
    try:
        clean = os.path.join(base, "clean")
        copy_repo(clean)
        rc, passed, failed, out = run_once(clean, chunks, a.seed, a.n)
        print(f"seed {a.seed}: {seqs} sequences, {calls} calls generated ({len(chunks)} filetests)")
        print("answers the model expects: " + ", ".join(f"{k} {v}" for k, v in sorted(answers.items(), key=lambda x: -x[1])))
        kinds = collections.Counter()
        for k, v in answers.items():
            kinds[k.split(":")[0] if k.split(":")[0] in ("allow", "hold", "deny", "panic") else "ok or tab id"] += v
        print("by kind: " + ", ".join(f"{k} {kinds[k]}" for k in ("allow", "hold", "deny", "panic", "ok or tab id")))
        if rc == 0 and len(passed) == len(chunks) and not failed:
            print(f"CLEAN realm: {seqs} sequences, {calls} calls, 0 mismatches (gno test passed all {len(passed)} difftest filetests)")
        else:
            ok = False
            print(f"CLEAN realm: MISMATCH or failure (rc {rc}, {len(passed)}/{len(chunks)} difftest filetests passed, failed: {failed})")
            print(explain(out, chunks))
        plants = [] if a.plant == "none" else [p for p in PLANTS if a.plant in ("all", p[0])]
        if a.plant not in ("all", "none") and not plants:
            sys.exit("no such planted bug: " + a.plant)
        caught = 0
        for pid, what, f, orig, bad in plants:
            d = os.path.join(base, pid)
            copy_repo(d)
            path = os.path.join(d, f)
            src = open(path).read()
            if src.count(orig) != 1:
                print(f"PLANT {pid} ({what}): could not plant (pattern not found once): run FAILS")
                ok = False
                continue
            open(path, "w").write(src.replace(orig, bad))
            rc, passed, failed, out = run_once(d, chunks, a.seed, a.n)
            if rc != 0 and mismatch_of(out):
                caught += 1
                m = mismatch_of(out)
                print(f"PLANT {pid} ({what}): CAUGHT at sequence {m.group(2)} op {m.group(1)}: realm '{m.group(4)}' vs model '{m.group(5)}'"
                      if m.group(4) != m.group(5) else f"PLANT {pid} ({what}): CAUGHT at sequence {m.group(2)} op {m.group(1)} (state differs, answer '{m.group(4)}')")
            else:
                ok = False
                print(f"PLANT {pid} ({what}): NOT CAUGHT (rc {rc})" + ("" if rc == 0 else " - failed without a MISMATCH:\n" + out[-1500:]))
        if plants:
            print(f"planted bugs caught: {caught}/{len(plants)}")
    finally:
        if not a.keep:
            shutil.rmtree(base, ignore_errors=True)
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
