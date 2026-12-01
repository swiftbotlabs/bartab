// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
)

var (
	owner   = testutils.TestAddress("owner")
	agent   = testutils.TestAddress("agent")
	brewery = testutils.TestAddress("brewery")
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


func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	send(10_000_000)
	id := bartab.OpenTab(cross(cur), agent, 1_000, 2_500, 3600, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "brewery", brewery)
	testing.SetRealm(testing.NewUserRealm(agent))
	for i := 0; i < 400; i++ {
		bartab.Order(cross(cur), id, brewery, 5_000, "", "") // over the per-payment cap: one more pending hold each time
	}
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Freeze(cross(cur), id)
	println(bartab.LastDecision(id))
}

// Output:
// freeze frozen 0
