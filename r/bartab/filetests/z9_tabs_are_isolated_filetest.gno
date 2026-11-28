// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"chain/banker"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
)

var (
	owner   = testutils.TestAddress("owner")
	agent   = testutils.TestAddress("agent")
	brewery = testutils.TestAddress("brewery")
	bard    = testutils.TestAddress("bard")
	thief   = testutils.TestAddress("thief")
	realmA  = chain.PackageAddress("gno.land/r/barkeep/bartab")
	t0      = int64(1_764_158_400) // 2025-11-26 12:00 UTC
)

func at(t int64) {
	ctx := testing.GetContext()
	ctx.Time = time.Unix(t, 0)
	ctx.Height = 100 + (t-t0)/5
	ctx.OriginSend = nil
	testing.SetContext(ctx)
}

func send(amount int64) {
	coins := chain.Coins{{"ugnot", amount}}
	testing.IssueCoins(realmA, coins) // the coins the user attached arrive at the realm
	testing.SetOriginSend(coins)
}

func bal(a address) int64 { return banker.NewReadonlyBanker().GetCoin(a, "ugnot") }
var (
	owner2 = testutils.TestAddress("owner2")
	agent2 = testutils.TestAddress("agent2")
)

func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	send(1_000_000)
	a := bartab.OpenTab(cross(cur), agent, 100_000, 250_000, 60, 0)
	testing.SetRealm(testing.NewUserRealm(owner2))
	send(2_000_000)
	b := bartab.OpenTab(cross(cur), agent2, 100_000, 250_000, 60, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), a, "brewery", brewery)
	testing.SetRealm(testing.NewUserRealm(owner2))
	bartab.SetPayee(cross(cur), b, "brewery", brewery)
	at(t0 + 61)
	// the same idempotency key on two tabs: each tab pays once
	testing.SetRealm(testing.NewUserRealm(agent))
	println("a:", bartab.Order(cross(cur), a, brewery, 90_000, "", "k1"))
	testing.SetRealm(testing.NewUserRealm(agent2))
	println("b:", bartab.Order(cross(cur), b, brewery, 90_000, "", "k1"))
	testing.SetRealm(testing.NewUserRealm(agent))
	println("a retry:", bartab.Order(cross(cur), a, brewery, 90_000, "", "k1"))
	println("balances", bartab.Balance(a), bartab.Balance(b), "brewery", bal(brewery))
	// daily totals are per tab: tab a reaches its cap, tab b still pays
	println("a:", bartab.Order(cross(cur), a, brewery, 90_000, "", "k2"))
	println("a:", bartab.Order(cross(cur), a, brewery, 90_000, "", "k3"))
	testing.SetRealm(testing.NewUserRealm(agent2))
	println("b:", bartab.Order(cross(cur), b, brewery, 90_000, "", "k2"))
	// freezing tab a leaves tab b alone
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Freeze(cross(cur), a)
	testing.SetRealm(testing.NewUserRealm(agent))
	println("a:", bartab.Order(cross(cur), a, brewery, 1_000, "", ""))
	testing.SetRealm(testing.NewUserRealm(agent2))
	println("b:", bartab.Order(cross(cur), b, brewery, 1_000, "", ""))
	// tab a's agent can't order on tab b
	testing.SetRealm(testing.NewUserRealm(agent))
	bartab.Order(cross(cur), b, brewery, 1_000, "", "")
}

// Output:
// a: allow
// b: allow
// a retry: allow
// balances 910000 1910000 brewery 180000
// a: allow
// a: hold:1:over-daily-cap
// b: allow
// a: deny:frozen
// b: allow

// Error:
// only the tab's agent can order
