// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
	"gno.land/r/gnoland/wugnot"
	"gno.land/r/gnoswap/router/vmock"
)

var (
	owner  = testutils.TestAddress("owner")
	agent  = testutils.TestAddress("agent")
	vendor = testutils.TestAddress("vendor")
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

// A wugnot tab: the agent pays a vendor in wugnot and buys a token through the Gnoswap router proxy (a test-only
// implementation behind it). Every swap passes the same policy as a payment to the router, plus the swap list and the
// router-quote floor; the bought tokens land with the owner; the router's allowance is back to 0 after each swap.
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
	id := bartab.OpenTokenTab(cross(cur), WUG, 5_000_000, agent, 1_000_000, 2_000_000, 3600, 0)
	println("tab", id, "token", bartab.TokenOf(id), "balance", bartab.Balance(id), "owner wugnot", wugnot.BalanceOf(owner))
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "gnoswap", router)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "vendor", vendor)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.AllowSwap(cross(cur), id, MGNS, 100)

	at(t0 + 10)
	testing.SetRealm(testing.NewUserRealm(agent))
	println("new router address:", bartab.SwapOrder(cross(cur), id, MGNS, 3000, 500_000, 2_080_000, "", "k1"))
	println("not on swap list:  ", bartab.SwapOrder(cross(cur), id, WUG, 3000, 500_000, 1, "", ""))
	println("junk minimum:      ", bartab.SwapOrder(cross(cur), id, MGNS, 3000, 500_000, 1, "", ""))
	println("no such fee tier:  ", bartab.SwapOrder(cross(cur), id, MGNS, 42, 500_000, 2_080_000, "", ""))

	at(t0 + 3700)
	testing.SetRealm(testing.NewUserRealm(agent))
	println("swap:              ", bartab.SwapOrder(cross(cur), id, MGNS, 3000, 500_000, 2_080_000, "buy GNS", "k2"))
	println("retry same key:    ", bartab.SwapOrder(cross(cur), id, MGNS, 3000, 500_000, 2_080_000, "buy GNS", "k2"))
	println("swaps at router", vmock.Swaps, "owner MGNS", vmock.Token.BalanceOf(owner), "agent MGNS", vmock.Token.BalanceOf(agent),
		"tab", bartab.Balance(id), "router allowance", wugnot.Allowance(realmA, router))
	println("pay vendor:        ", bartab.Order(cross(cur), id, vendor, 100_000, "invoice 7", ""))
	println("vendor wugnot", wugnot.BalanceOf(vendor))
	println("transfer to router:", bartab.Order(cross(cur), id, router, 100, "", ""))
	println("over per-payment:  ", bartab.SwapOrder(cross(cur), id, MGNS, 3000, 1_200_000, 5_000_000, "", ""))

	at(t0 + 3800)
	testing.SetRealm(testing.NewCodeRealm("gno.land/r/test/pricebot"))
	vmock.SetRate(cross(cur), 3000) // the price moves before the owner answers
	testing.SetRealm(testing.NewUserRealm(owner))
	println("approve, stale:    ", bartab.Approve(cross(cur), id, 2))
	println("swaps at router", vmock.Swaps, "tab", bartab.Balance(id))
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.CloseTab(cross(cur), id)
	println("closed; owner wugnot", wugnot.BalanceOf(owner), "bartab wugnot", wugnot.BalanceOf(realmA))
	println(bartab.LastDecision(id))
}

// Output:
// tab 1 token gno.land/r/gnoland/wugnot.wugnot balance 5000000 owner wugnot 5000000
// new router address: hold:1:payee-hold
// not on swap list:   deny:swap-not-allowed
// junk minimum:       deny:min-out-below-quote
// no such fee tier:   deny:bad-fee
// swap:               allow
// retry same key:     allow
// swaps at router 1 owner MGNS 2086000 agent MGNS 0 tab 4500000 router allowance 0
// pay vendor:         allow
// vendor wugnot 100000
// transfer to router: deny:router-is-for-swaps
// over per-payment:   hold:2:over-per-payment
// approve, stale:     deny:quote-below-min-out
// swaps at router 1 tab 4400000
// closed; owner wugnot 9400000 bartab wugnot 0
// close closed 4400000
