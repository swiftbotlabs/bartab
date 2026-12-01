package spendpolicy

import (
	"strconv"
	"strings"
	"testing"
)

// Differential test: refSequences (sequences_data_test.gno) were generated, with their expected outcomes, by a separate Python
// reference written from this package's documented rules (scripts/ref_spendpolicy.py). Every order's decision AND the tab's
// whole state after every step must match the reference. Regenerate: python3 scripts/ref_spendpolicy.py 1000 20261201

var refAddrs = []address{bar, kitchen, stranger, address("g1nobodynobodynobodynobodynobodynobod0d")}

func atoi(t *testing.T, s string) int64 {
	v, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		t.Fatalf("bad number %q", s)
	}
	return v
}

func TestSequencesMatchPythonReference(t *testing.T) {
	orders, steps := 0, 0
	for i, line := range refSequences {
		f := strings.Split(line, "|")
		pc := strings.Split(f[0], ",")
		p := Policy{PerPayment: atoi(t, pc[0]), DailyCap: atoi(t, pc[1]), PayeeHoldSecs: 0, ExpiresAt: atoi(t, pc[2])}
		if f[1] != "" {
			for j, py := range strings.Split(f[1], ";") {
				au := strings.Split(py, ":")
				p.Payees = append(p.Payees, Payee{Name: "p" + strconv.Itoa(j), Addr: refAddrs[atoi(t, au[0])], UsableAt: atoi(t, au[1])})
			}
		}
		sc := strings.Split(f[2], ",")
		s := State{Balance: atoi(t, sc[0]), SpentToday: atoi(t, sc[1]), SpentDay: atoi(t, sc[2]), Frozen: sc[3] == "1"}
		for k, st := range strings.Split(f[3], ";") {
			x := strings.Split(st, ",")
			steps++
			if x[0] == "F" {
				s.Frozen = x[1] == "1"
				continue
			}
			orders++
			q := Request{To: refAddrs[atoi(t, x[1])], Amount: atoi(t, x[2]), Now: atoi(t, x[3]), SessionExpiresAt: atoi(t, x[4]), OwnerApproved: x[5] == "1"}
			d := Check(p, s, q)
			if d.String() != x[6] {
				t.Fatalf("sequence %d step %d: Gno says %s, Python reference says %s", i, k, d.String(), x[6])
			}
			if d.Kind == Allow {
				s = Record(s, q.Amount, q.Now)
			}
			if s.Balance != atoi(t, x[7]) || s.SpentToday != atoi(t, x[8]) || s.SpentDay != atoi(t, x[9]) {
				t.Fatalf("sequence %d step %d: state %d/%d/%d, reference %s/%s/%s", i, k, s.Balance, s.SpentToday, s.SpentDay, x[7], x[8], x[9])
			}
		}
	}
	if len(refSequences) < 1000 || orders == 0 {
		t.Fatalf("only %d sequences / %d orders: the differential test is not running", len(refSequences), orders)
	}
	println("differential:", len(refSequences), "sequences,", orders, "orders,", steps, "steps match the Python reference")
}
