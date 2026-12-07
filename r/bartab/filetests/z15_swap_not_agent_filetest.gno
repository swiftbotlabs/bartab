// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
	"gno.land/r/gnoland/wugnot"
	_ "gno.land/r/gnoswap/router/vmock"
)

var (
	owner  = testutils.TestAddress("owner")
	agent  = testutils.TestAddress("agent")
	thief  = testutils.TestAddress("thief")
	realmA = chain.PackageAddress("gno.land/r/barkeep/bartab")
	router = chain.PackageAddress("gno.land/r/gnoswap/router")
	wugnotA = chain.PackageAddress("gno.land/r/gnoland/wugnot")
	t0     = int64(1_764_158_400)
)

const (
	WUG  = "gno.land/r/gnoland/wugnot.wugnot"
	MGNS = "gno.land/r/gnoswap/router/vmock.MGNS"
)

func at(t int64) {
	ctx := testing.GetContext()
	ctx.Time = time.Unix(t, 0)
	ctx.Height = 100 + (t-t0)/5
	ctx.OriginSend = nil
	testing.SetContext(ctx)
}

// Only the tab's agent can order a swap: anyone else is stopped before any policy check or token move.
func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	coins := chain.Coins{{"ugnot", 10_000_000}}
	testing.IssueCoins(wugnotA, coins)
	testing.SetOriginSend(coins)
	wugnot.Deposit(cross(cur))
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	wugnot.Approve(cross(cur), realmA, 5_000_000)
	testing.SetRealm(testing.NewUserRealm(owner))
	id := bartab.OpenTokenTab(cross(cur), WUG, 5_000_000, agent, 1_000_000, 2_000_000, 0, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "gnoswap", router)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.AllowSwap(cross(cur), id, MGNS, 100)
	at(t0 + 10)
	testing.SetRealm(testing.NewUserRealm(thief))
	bartab.SwapOrder(cross(cur), id, MGNS, 3000, 500_000, 2_080_000, "", "")
}

// Error:
// only the tab's agent can order
