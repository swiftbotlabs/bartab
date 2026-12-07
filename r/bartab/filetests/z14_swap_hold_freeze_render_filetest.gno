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
	owner   = testutils.TestAddress("owner")
	agent   = testutils.TestAddress("agent")
	realmA  = chain.PackageAddress("gno.land/r/barkeep/bartab")
	router  = chain.PackageAddress("gno.land/r/gnoswap/router")
	wugnotA = chain.PackageAddress("gno.land/r/gnoland/wugnot")
	t0      = int64(1_764_158_400)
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

// The owner approves a held swap and it fills at the pool's price, within the agent's minimum; Freeze refuses the next
// swap; a GNOT tab can't swap; the tab page and the front page show the token, the swap list and the swap counts.
func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	coins := chain.Coins{{"ugnot", 3_000_000}}
	testing.IssueCoins(wugnotA, coins)
	testing.SetOriginSend(coins)
	wugnot.Deposit(cross(cur))
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	wugnot.Approve(cross(cur), realmA, 2_000_000)
	testing.SetRealm(testing.NewUserRealm(owner))
	id := bartab.OpenTokenTab(cross(cur), WUG, 2_000_000, agent, 300_000, 1_000_000, 0, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "gnoswap", router)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.AllowSwap(cross(cur), id, MGNS, 50)

	at(t0 + 1)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.SwapOrder(cross(cur), id, MGNS, 3000, 400_000, 1_661_000, "", "")) // over 300k per payment: held
	testing.SetRealm(testing.NewUserRealm(owner))
	println(bartab.Approve(cross(cur), id, 1))
	println("owner MGNS", vmock.Token.BalanceOf(owner), "tab", bartab.Balance(id), "allowance", wugnot.Allowance(realmA, router))

	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Freeze(cross(cur), id)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.SwapOrder(cross(cur), id, MGNS, 3000, 100_000, 416_000, "", ""))

	// a GNOT tab cannot swap
	testing.SetRealm(testing.NewUserRealm(owner))
	g := chain.Coins{{"ugnot", 1_000_000}}
	testing.IssueCoins(realmA, g)
	testing.SetOriginSend(g)
	gid := bartab.OpenTab(cross(cur), agent, 100_000, 500_000, 0, 0)
	at(t0 + 2)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.SwapOrder(cross(cur), gid, MGNS, 3000, 100_000, 416_000, "", ""))

	page := bartab.Render("tab/1")
	for _, want := range []string{"| Unit | wugnot, wrapped GNOT: amounts are shown in GNOT (1 GNOT = 1,000,000 wugnot) · `gno.land/r/gnoland/wugnot.wugnot` |", "| Balance | 1.6 GNOT (wugnot) |", "## Swaps the agent may order",
		"| MGNS `gno.land/r/gnoswap/router/vmock.MGNS` | 50 bps (0.5%) |", "got 1.6688 MGNS → owner", "refused: tab frozen"} {
		println(strings.Contains(page, want), want)
	}
	home := bartab.Render("")
	println(strings.Contains(home, "| 2 | 1 | 1 | 1 | 2 | 0 GNOT |"), strings.Contains(home, "Paid out of wugnot tabs (payments and swaps): 0.4 GNOT (wugnot)"))
}

// Output:
// hold:1:over-per-payment
// allow
// owner MGNS 1668800 tab 1600000 allowance 0
// deny:frozen
// deny:not-a-token-tab
// true | Unit | wugnot, wrapped GNOT: amounts are shown in GNOT (1 GNOT = 1,000,000 wugnot) · `gno.land/r/gnoland/wugnot.wugnot` |
// true | Balance | 1.6 GNOT (wugnot) |
// true ## Swaps the agent may order
// true | MGNS `gno.land/r/gnoswap/router/vmock.MGNS` | 50 bps (0.5%) |
// true got 1.6688 MGNS → owner
// true refused: tab frozen
// true true
