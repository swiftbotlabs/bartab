package spendpolicy

import (
	"strconv"
	"testing"
)

// Property tests: thousands of random policies, states and orders (a fixed-seed xorshift generator, so a failure always
// reproduces), each checked against the rules the realm relies on, whatever the inputs.

type rng struct{ s uint64 }

func (r *rng) next() uint64 {
	r.s ^= r.s << 13
	r.s ^= r.s >> 7
	r.s ^= r.s << 17
	return r.s
}

func (r *rng) n(max int64) int64 { return int64(r.next() % uint64(max)) }

// pick returns a small number most of the time and an extreme value sometimes, so boundaries and overflow get hit.
func (r *rng) pick(small int64) int64 {
	switch r.n(10) {
	case 0:
		return 0
	case 1:
		return -r.n(small) - 1
	case 2:
		return 9_223_372_036_854_775_807 - r.n(3)
	default:
		return r.n(small)
	}
}

func randomCase(r *rng) (Policy, State, Request) {
	now := int64(1_764_000_000) + r.n(3*86400)
	p := Policy{PerPayment: r.pick(5_000), DailyCap: r.pick(20_000), PayeeHoldSecs: r.n(7200), ExpiresAt: 0}
	if r.n(4) == 0 {
		p.ExpiresAt = now - 3600 + r.n(7200)
	}
	addrs := []address{bar, kitchen, stranger}
	for i := 0; i < int(r.n(3)); i++ {
		p.Payees = append(p.Payees, Payee{Name: "p" + strconv.Itoa(i), Addr: addrs[i], UsableAt: now - 3600 + r.n(7200)})
	}
	s := State{Balance: r.pick(50_000), SpentToday: r.pick(20_000), SpentDay: DayOf(now) - r.n(2), Frozen: r.n(8) == 0}
	q := Request{To: addrs[r.n(3)], Amount: r.pick(6_000), Now: now, OwnerApproved: r.n(3) == 0}
	if r.n(5) == 0 {
		q.SessionExpiresAt = now - 600 + r.n(1200)
	}
	return p, s, q
}

const cases = 4000

func TestPropertyAllowIsSafe(t *testing.T) {
	r := &rng{s: 0x9E3779B97F4A7C15}
	for i := 0; i < cases; i++ {
		p, s, q := randomCase(r)
		d := Check(p, s, q)
		if d.Kind != Allow {
			continue
		}
		where := "case " + strconv.Itoa(i)
		if s.Frozen {
			t.Fatalf("%s: paid from a frozen tab", where)
		}
		if q.Amount <= 0 || q.Amount > s.Balance {
			t.Fatalf("%s: paid %d with balance %d", where, q.Amount, s.Balance)
		}
		if _, ok := FindPayee(p, q.To); !ok {
			t.Fatalf("%s: paid an address that is not a payee", where)
		}
		if p.ExpiresAt > 0 && q.Now >= p.ExpiresAt {
			t.Fatalf("%s: paid after the tab expired", where)
		}
		if q.SessionExpiresAt > 0 && q.Now >= q.SessionExpiresAt {
			t.Fatalf("%s: paid on an expired session key", where)
		}
		if !q.OwnerApproved {
			py, _ := FindPayee(p, q.To)
			if q.Now < py.UsableAt || q.Amount > p.PerPayment || SpentOn(s, q.Now)+q.Amount > p.DailyCap {
				t.Fatalf("%s: a soft limit was passed without approval", where)
			}
		}
	}
}

func TestPropertyApprovalNeverLiftsADeny(t *testing.T) {
	r := &rng{s: 0xD1B54A32D192ED03}
	for i := 0; i < cases; i++ {
		p, s, q := randomCase(r)
		q.OwnerApproved = false
		plain := Check(p, s, q)
		q.OwnerApproved = true
		approved := Check(p, s, q)
		if plain.Kind == Deny && (approved.Kind != Deny || approved.Reason != plain.Reason) {
			t.Fatalf("case %d: approval turned %s into %s", i, plain.String(), approved.String())
		}
		if plain.Kind != Deny && approved.Kind != Allow {
			t.Fatalf("case %d: approval of a %s gave %s", i, plain.String(), approved.String())
		}
	}
}

func TestPropertyRecordKeepsTheBooks(t *testing.T) {
	r := &rng{s: 0x94D049BB133111EB}
	n := 0
	for i := 0; i < cases; i++ {
		p, s, q := randomCase(r)
		if Check(p, s, q).Kind != Allow {
			continue
		}
		n++
		after := Record(s, q.Amount, q.Now)
		if after.Balance != s.Balance-q.Amount || after.Balance < 0 {
			t.Fatalf("case %d: balance %d -> %d after paying %d", i, s.Balance, after.Balance, q.Amount)
		}
		if after.SpentToday != SpentOn(s, q.Now)+q.Amount || after.SpentDay != DayOf(q.Now) {
			t.Fatalf("case %d: daily total wrong", i)
		}
	}
	if n < 50 {
		t.Fatalf("only %d allowed cases: the generator is too strict to test anything", n)
	}
}

func TestPropertyCheckNeverPanics(t *testing.T) {
	r := &rng{s: 0xBF58476D1CE4E5B9}
	for i := 0; i < cases; i++ {
		p, s, q := randomCase(r)
		_ = Check(p, s, q) // a panic here fails the test
	}
}
