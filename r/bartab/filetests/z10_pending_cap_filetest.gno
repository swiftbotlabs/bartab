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


// A runaway agent can't pile up holds: after 20 orders waiting for the owner, the next one is refused; answering one frees a slot,
// and Freeze cancels exactly the 20 that wait.
func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	send(10_000_000)
	id := bartab.OpenTab(cross(cur), agent, 1_000, 2_500, 3600, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "brewery", brewery)
	testing.SetRealm(testing.NewUserRealm(agent))
	for i := 0; i < 20; i++ {
		bartab.Order(cross(cur), id, brewery, 5_000, "", "")
	}
	println(bartab.Order(cross(cur), id, brewery, 5_000, "", "")) // 21st: refused
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Reject(cross(cur), id, 3)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.Order(cross(cur), id, brewery, 5_000, "", "")) // a slot is free again: held as hold 21
	println(bartab.Order(cross(cur), id, brewery, 5_000, "", "")) // full again
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Freeze(cross(cur), id)
	println(bartab.LastDecision(id))
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Approve(cross(cur), id, 21) // cancelled by the freeze
}

// Output:
// deny:too-many-pending
// hold:21:payee-hold
// deny:too-many-pending
// freeze frozen 0

// Error:
// hold is cancelled
