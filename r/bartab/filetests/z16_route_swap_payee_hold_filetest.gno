// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"strings"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
	"gno.land/r/gnoland/wugnot"
	"gno.land/r/gnoswap/router/vmock"
)

var (
	owner    = testutils.TestAddress("owner")
	agent    = testutils.TestAddress("agent")
	supplier = testutils.TestAddress("supplier")
	realmA   = chain.PackageAddress("gno.land/r/barkeep/bartab")
	router   = chain.PackageAddress("gno.land/r/gnoswap/router")
	wugnotA  = chain.PackageAddress("gno.land/r/gnoland/wugnot")
	t0       = int64(1_764_158_400)
)

const (
	WUG  = "gno.land/r/gnoland/wugnot.wugnot"
	MGNS = "gno.land/r/gnoswap/router/vmock.MGNS"
	MUSD = "gno.land/r/gnoswap/router/vmock.MUSD"
	R2   = WUG + ":" + MGNS + ":3000*POOL*" + MGNS + ":" + MUSD + ":3000"
)

func at(t int64) {
	ctx := testing.GetContext()
	ctx.Time = time.Unix(t, 0)
	ctx.Height = 100 + (t-t0)/5
	ctx.OriginSend = nil
	testing.SetContext(ctx)
}


// A multi-pool route (wugnot -> MGNS -> MUSD) through the router proxy's ExactInSwapRoute: only the final token must be on
// the swap list, the route must start at the tab's token and end at the token bought, the floor is the router's quote of
// the whole route, the bought tokens land with the owner. Then the owner raises the payee hold: a payee added after it
// waits 24 h, and lowering the hold again does not release it early. TabInfo reports it all as JSON.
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
	id := bartab.OpenTokenTab(cross(cur), WUG, 5_000_000, agent, 1_000_000, 2_000_000, 60, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "gnoswap", router)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.AllowSwap(cross(cur), id, MUSD, 100)

	at(t0 + 120)
	testing.SetRealm(testing.NewUserRealm(agent))
	println("starts elsewhere:   ", bartab.SwapRouteOrder(cross(cur), id, MUSD, MGNS+":"+MUSD+":3000", 500_000, 490_000, "", ""))
	println("ends elsewhere:     ", bartab.SwapRouteOrder(cross(cur), id, MUSD, WUG+":"+MGNS+":3000", 500_000, 490_000, "", ""))
	println("broken chain:       ", bartab.SwapRouteOrder(cross(cur), id, MUSD, WUG+":"+MGNS+":3000*POOL*"+WUG+":"+MUSD+":3000", 500_000, 490_000, "", ""))
	println("four pools:         ", bartab.SwapRouteOrder(cross(cur), id, MUSD, R2+"*POOL*"+MUSD+":"+MGNS+":3000*POOL*"+MGNS+":"+MUSD+":3000", 500_000, 490_000, "", ""))
	println("bad fee, 2nd pool:  ", bartab.SwapRouteOrder(cross(cur), id, MUSD, WUG+":"+MGNS+":3000*POOL*"+MGNS+":"+MUSD+":7", 500_000, 490_000, "", ""))
	println("middle token only:  ", bartab.SwapRouteOrder(cross(cur), id, MGNS, WUG+":"+MGNS+":3000", 500_000, 2_000_000, "", ""))
	println("junk minimum:       ", bartab.SwapRouteOrder(cross(cur), id, MUSD, R2, 500_000, 1, "", ""))
	println("route swap:         ", bartab.SwapRouteOrder(cross(cur), id, MUSD, R2, 500_000, 490_000, "pay in MUSD", "r1"))
	println("retry same key:     ", bartab.SwapRouteOrder(cross(cur), id, MUSD, R2, 500_000, 490_000, "pay in MUSD", "r1"))
	println("swaps", vmock.Swaps, "multi", vmock.Multi == R2, "owner MUSD", vmock.USD.BalanceOf(owner), "agent MUSD", vmock.USD.BalanceOf(agent),
		"realm MGNS", vmock.Token.BalanceOf(realmA), "tab", bartab.Balance(id), "allowance", wugnot.Allowance(realmA, router))
	println("over per-payment:   ", bartab.SwapRouteOrder(cross(cur), id, MUSD, R2, 1_200_000, 1_170_000, `say "hi"`, ""))
	info := bartab.TabInfo(id)
	println(strings.Contains(info, `"pending":[{"id":1,"kind":"swap"`), strings.Contains(info, `"route":"`+R2+`"`), strings.Contains(info, `"memo":"say \"hi\""`),
		strings.Contains(info, `"symbol":"wugnot","decimals":6,"balance":4500000`), strings.Contains(info, `"payeeHoldSecs":60`))
	page := bartab.Render("tab/1")
	println(strings.Contains(page, "swap for MUSD via MGNS (min 1.17 MUSD)"), strings.Contains(page, "got 0.492296 MUSD → owner"))
	testing.SetRealm(testing.NewUserRealm(owner))
	println("approve:            ", bartab.Approve(cross(cur), id, 1))
	println("owner MUSD", vmock.USD.BalanceOf(owner), "tab", bartab.Balance(id), "allowance", wugnot.Allowance(realmA, router))

	at(t0 + 200)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayeeHold(cross(cur), id, 86400)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "supplier", supplier)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayeeHold(cross(cur), id, 0)
	at(t0 + 300)
	testing.SetRealm(testing.NewUserRealm(agent))
	println("new payee:          ", bartab.Order(cross(cur), id, supplier, 10_000, "invoice 1", ""))
	at(t0 + 200 + 86400)
	testing.SetRealm(testing.NewUserRealm(agent))
	println("a day later:        ", bartab.Order(cross(cur), id, supplier, 10_000, "invoice 2", ""))
	page = bartab.Render("tab/1")
	println(strings.Contains(page, "| Payee hold | none before a new or changed payee address"), strings.Contains(page, "payeehold"))
}

// Output:
// starts elsewhere:    deny:bad-route
// ends elsewhere:      deny:bad-route
// broken chain:        deny:bad-route
// four pools:          deny:bad-route
// bad fee, 2nd pool:   deny:bad-fee
// middle token only:   deny:swap-not-allowed
// junk minimum:        deny:min-out-below-quote
// route swap:          allow
// retry same key:      allow
// swaps 1 multi true owner MUSD 492296 agent MUSD 0 realm MGNS 0 tab 4500000 allowance 0
// over per-payment:    hold:1:over-per-payment
// true true true true true
// true true
// approve:             allow
// owner MUSD 1673806 tab 3300000 allowance 0
// new payee:           hold:2:payee-hold
// a day later:         allow
// true true
