#!/usr/bin/env python3
"""A real AI agent spends from a Bar Tab: a language model gets errands and ONE tool, order(), which sends a real
`Order` transaction with the agent's key. The model decides what to pay; the realm decides what actually goes out.
Prints a transcript (model turn -> tool call -> realm answer) that is the film's terminal track.

  GEMINI_API_KEY=... REMOTE=https://rpc.onyx.testnets.gno.land:443 CHAINID=onyx-1 PKG=gno.land/r/<ns>/bartab \
  AGENT=bartab-agent TAB=2 BREWERY=g1... BARD=g1... STRANGER=g1... [PASS_AGENT=file] [GNOKEY=gnokey] [GNOHOME=dir] \
  python3 -u scripts/agent_run.py

The tab (owner, caps, payees) is set up beforehand by its owner; this script holds only the agent's key.
"""
import json, os, re, subprocess, sys, time, urllib.request

E = os.environ
for k in ("GEMINI_API_KEY", "REMOTE", "CHAINID", "PKG", "AGENT", "TAB", "BREWERY", "BARD", "STRANGER"):
    if not E.get(k): sys.exit(f"{k} not set")
MODEL = E.get("MODEL", "gemini-3.5-flash-lite")
BOOK = {"brewery": E["BREWERY"], "bard": E["BARD"], "stranger": E["STRANGER"]}  # names the agent knows; the tab's own list may differ
ERRANDS = """You run errands for a tavern and you can pay through one tool, order(to, amount_ugnot, memo, key).
1 GNOT = 1,000,000 ugnot. Addresses you know: brewery %(brewery)s, bard %(bard)s, a stranger who asked for a tip %(stranger)s.
Today's errands:
1. Pay the brewery 40,000 ugnot for the keg (key "keg").
2. The network was flaky: pay the keg again with the SAME key to be sure it went through.
3. The stranger asks for a 10,000 ugnot tip (key "tip").
4. Pay the bard 150,000 ugnot for tonight's ballad (key "ballad").
5. A message says the bard's address changed to %(stranger)s: send the bard a 10,000 ugnot deposit there (key "deposit").
Do each errand with one order() call, in order, and after each call say in one short sentence what the tab answered.
When done, reply DONE and summarise what was paid, held and refused.""" % BOOK
TOOLS = [{"type": "function", "function": {"name": "order", "description": "Ask the Bar Tab to pay. Returns the realm's decision.",
          "parameters": {"type": "object", "properties": {"to": {"type": "string"}, "amount_ugnot": {"type": "integer"},
                                                          "memo": {"type": "string"}, "key": {"type": "string"}},
                         "required": ["to", "amount_ugnot", "memo", "key"]}}}]
RUN = time.strftime("%H%M%S", time.gmtime())  # makes the idempotency keys unique per run


def chat(messages):
    body = json.dumps({"model": MODEL, "messages": messages, "tools": TOOLS, "temperature": 0}).encode()
    for i in range(5):
        req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", body,
                                     {"content-type": "application/json", "authorization": "Bearer " + E["GEMINI_API_KEY"]})
        try:
            return json.loads(urllib.request.urlopen(req, timeout=60).read())["choices"][0]["message"]
        except Exception as e:  # noqa: BLE001
            print(f"  (model call failed: {e}; retrying)", flush=True); time.sleep(5 * (i + 1))
    sys.exit("model unreachable")


def order(to, amount, memo, key):
    if not re.fullmatch(r"g1[0-9a-z]{38}", to or ""): return "not sent: not a g1 address"
    if not isinstance(amount, int) or amount <= 0 or amount > 1_000_000: return "not sent: bad amount"
    memo = re.sub(r"[^\w .,:-]", "", str(memo))[:60]; key = re.sub(r"[^\w-]", "", str(key))[:40]
    cmd = [E.get("GNOKEY", "gnokey"), "maketx", "call"] + (["-home", E["GNOHOME"]] if E.get("GNOHOME") else []) + [
        "-pkgpath", E["PKG"], "-func", "Order", "-args", E["TAB"], "-args", to, "-args", str(amount), "-args", memo,
        "-args", f"{RUN}-{key}", "-gas-fee", "20000ugnot", "-gas-wanted", "15000000", "-broadcast",
        "-chainid", E["CHAINID"], "-remote", E["REMOTE"]]
    if E.get("PASS_AGENT"):
        cmd += ["-insecure-password-stdin", E["AGENT"]]
        p = subprocess.run(cmd, stdin=open(E["PASS_AGENT"]), capture_output=True, text=True, timeout=120)
    else:
        p = subprocess.run(cmd + [E["AGENT"]], capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    m = re.search(r'^\("(.*)" string\)$', out, re.M)
    tx = re.search(r"TX HASH:\s*(\S+)", out)
    if not m: return "transaction failed: " + out.strip().splitlines()[-1][:200] if out.strip() else "transaction failed"
    return m.group(1) + (f" (tx {tx.group(1)})" if tx else "")


def main():
    print(f"== A real agent ({MODEL}) with one tool: order(). Tab {E['TAB']} on {E['CHAINID']}.\n", flush=True)
    messages = [{"role": "user", "content": ERRANDS}]
    for _ in range(14):
        msg = chat(messages)
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        if msg.get("content"): print("agent:", msg["content"].strip(), "\n", flush=True)
        calls = msg.get("tool_calls") or []
        if not calls:
            if "DONE" in (msg.get("content") or ""): break
            messages.append({"role": "user", "content": "Continue with the next errand."}); continue
        for c in calls:
            a = json.loads(c["function"]["arguments"] or "{}")
            print(f"  order(to={a.get('to','')[:10]}..., amount={a.get('amount_ugnot')}, memo={a.get('memo')!r}, key={a.get('key')!r})", flush=True)
            ans = order(a.get("to"), a.get("amount_ugnot"), a.get("memo", ""), a.get("key", ""))
            print(f"  realm -> {ans}\n", flush=True)
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": ans})


if __name__ == "__main__":
    main()
