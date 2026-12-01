#!/usr/bin/env python3
"""A separate Python reference for p/spendpolicy, and a generator of random spend sequences checked against it.

The reference below is written from the package's documented rules (the comment at the top of spendpolicy.gno), not translated
from the Gno code: fixed check order, first hit wins, Deny before Hold, an owner approval lifts a Hold but never a Deny, daily
window = UTC day of the block time, int64 overflow is a Deny.

  python3 scripts/ref_spendpolicy.py [N=1000] [seed]  -> writes p/spendpolicy/sequences_data_test.gno

Each sequence: one policy (0-3 payees out of 4 addresses, caps that include 0 and int64 extremes), one starting state, then
5-25 steps in time order. A step is an order (the expected decision is the reference's) or an owner freeze/unfreeze. After an
Allow (or an approved Hold), the payment is recorded: the balance, spent-today and day move exactly as the reference says, and the
Gno test compares the whole state after every step, not only the decisions.
"""
import random, sys

I64 = 2**63 - 1
DAY = 86400
ADDRS = 4  # bar, kitchen, stranger, nobody (index 3 is never on a list)


def day_of(t):
    return t // DAY  # times here are positive


def spent_on(st, now):
    return st['spent'] if st['day'] == day_of(now) else 0


def check(p, st, q):
    if st['frozen']:
        return 'deny:frozen'
    if p['expires'] > 0 and q['now'] >= p['expires']:
        return 'deny:policy-expired'
    if q['sess'] > 0 and q['now'] >= q['sess']:
        return 'deny:session-expired'
    if q['amt'] <= 0:
        return 'deny:bad-amount'
    payee = next((u for (a, u) in p['payees'] if a == q['to']), None)
    if payee is None:
        return 'deny:unknown-payee'
    if q['amt'] > st['bal']:
        return 'deny:insufficient-balance'
    spent = spent_on(st, q['now'])
    after = spent + q['amt']
    if after > I64 or spent < 0:
        return 'deny:overflow'
    if q['appr']:
        return 'allow'
    if q['now'] < payee:
        return 'hold:payee-hold'
    if q['amt'] > p['per']:
        return 'hold:over-per-payment'
    if after > p['daily']:
        return 'hold:over-daily-cap'
    return 'allow'


def record(st, amt, now):
    spent = spent_on(st, now)
    return {'bal': st['bal'] - amt, 'spent': spent + amt, 'day': day_of(now), 'frozen': st['frozen']}


def pick(r, small):
    k = r.randrange(12)
    if k == 0: return 0
    if k == 1: return -r.randrange(1, small + 1)
    if k == 2: return I64 - r.randrange(3)
    return r.randrange(small)


def sequence(r):
    now = 1_764_000_000 + r.randrange(3 * DAY)
    per, daily = pick(r, 5_000), pick(r, 20_000)
    if per > daily and r.randrange(2):  # mostly valid policies, like the realm enforces; sometimes not, Check must still hold up
        per, daily = daily, per
    p = {'per': per, 'daily': daily, 'expires': 0, 'payees': []}
    if r.randrange(4) == 0:
        p['expires'] = now + r.randrange(-3600, 4 * DAY)  # some start expired, most expire mid-sequence
    for a in r.sample(range(3), r.choice([0, 1, 2, 2, 3, 3, 3])):
        p['payees'].append((a, now - 3600 + r.randrange(4 * 3600)))
    st = {'bal': pick(r, 60_000), 'spent': max(0, pick(r, 20_000)), 'day': day_of(now) - r.randrange(2), 'frozen': r.randrange(25) == 0}
    start = dict(st)
    steps = []
    for _ in range(r.randrange(5, 26)):
        now += r.choice([0, 1, 60, 600, 3600, 4 * 3600, 20_000, DAY])
        if (st['frozen'] and r.randrange(3) == 0) or r.randrange(25) == 0:
            st = dict(st, frozen=not st['frozen'])
            steps.append(('F', st))
            continue
        listed = [a for a, _ in p['payees']]
        q = {'to': r.choice(listed) if listed and r.randrange(5) else r.randrange(ADDRS), 'amt': pick(r, 8_000) if r.randrange(3) == 0 else 1 + r.randrange(max(1, min(per if per > 0 else 3000, 6000))), 'now': now, 'sess': 0, 'appr': r.randrange(4) == 0}
        if r.randrange(5) == 0:
            q['sess'] = now + r.randrange(-600, 1200)
        # boundaries, on purpose: exactly at a cap, one over it, exactly at an expiry or a payee's usable time
        k = r.randrange(10)
        if k == 0: q['amt'] = per + r.choice([0, 1])
        elif k == 1: q['amt'] = daily - spent_on(st, now) + r.choice([0, 1])
        elif k == 2: q['amt'] = st['bal'] + r.choice([0, 1])
        elif k == 3 and p['payees']:
            a, u = r.choice(p['payees']); q['to'] = a
            if u > now: now = u - r.choice([0, 1]); q['now'] = now
        elif k == 4 and p['expires'] > now: now = p['expires'] - r.choice([0, 1]); q['now'] = now
        elif k == 5: q['sess'] = now + r.choice([0, 1])
        elif k == 6 and (now + 1) % DAY: now = (day_of(now) + 1) * DAY - r.choice([0, 1]); q['now'] = now
        q['amt'] = max(-I64 - 1, min(I64, q['amt']))  # an order's amount is an int64
        q['now'] = min(I64, q['now']); q['sess'] = min(I64, q['sess'])
        d = check(p, st, q)
        if d == 'allow':
            st = record(st, q['amt'], q['now'])
        steps.append(('O', q, d, st))
    return p, start, steps


def b(x):
    return '1' if x else '0'


def enc(p, st, steps):
    head = f"{p['per']},{p['daily']},{p['expires']}|" + ';'.join(f'{a}:{u}' for a, u in p['payees']) + \
           f"|{st['bal']},{st['spent']},{st['day']},{b(st['frozen'])}"
    parts = []
    for s in steps:
        if s[0] == 'F':
            parts.append(f"F,{b(s[1]['frozen'])}")
        else:
            _, q, d, after = s
            parts.append(f"O,{q['to']},{q['amt']},{q['now']},{q['sess']},{b(q['appr'])},{d},{after['bal']},{after['spent']},{after['day']}")
    return head + '|' + ';'.join(parts)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 20261201
    r = random.Random(seed)
    seqs = [sequence(r) for _ in range(n)]
    lines = [enc(*s) for s in seqs]
    from collections import Counter
    c = Counter(s[2] for p, st, steps in seqs for s in steps if s[0] == 'O')
    orders = sum(c.values())
    out = ['// Code generated by scripts/ref_spendpolicy.py ' + f'{n} {seed}' + '; DO NOT EDIT. Expected outcomes come from the Python reference.',
           '', 'package spendpolicy', '', f'const refSeed = {seed}', '',
           f'// {n} sequences, {orders} orders: ' + ', '.join(f'{k} {v}' for k, v in sorted(c.items())), 'var refSequences = []string{']
    out += [f'\t"{l}",' for l in lines] + ['}', '']
    open('p/spendpolicy/sequences_data_test.gno', 'w').write('\n'.join(out))
    print(f'{n} sequences, {orders} orders, {sum(1 for p,st,steps in seqs for s in steps if s[0]=="F")} freeze steps')
    for k, v in sorted(c.items()):
        print(f'  {k}: {v}')


if __name__ == '__main__':
    main()
