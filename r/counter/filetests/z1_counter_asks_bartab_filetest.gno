// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"strings"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
	"gno.land/r/barkeep/counter"
)

var (
	owner  = testutils.TestAddress("owner")
	agent  = testutils.TestAddress("agent")
	shop   = testutils.TestAddress("shop")
	thief  = testutils.TestAddress("thief")
	realmA = chain.PackageAddress("gno.land/r/barkeep/bartab")
	t0     = int64(1_764_158_400)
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
	testing.IssueCoins(realmA, coins)
	testing.SetOriginSend(coins)
}

func ask(cur realm, who address, id int, item string) {
	testing.SetRealm(testing.NewUserRealm(who))
	println(item, counter.Request(cross(cur), id, item))
}

func main(cur realm) {
	at(t0)
	// the shop opens its counter (a separate realm) and sets a menu
	testing.SetRealm(testing.NewUserRealm(shop))
	counter.Open(cross(cur))
	testing.SetRealm(testing.NewUserRealm(shop))
	counter.SetItem(cross(cur), "espresso", 300_000)
	testing.SetRealm(testing.NewUserRealm(shop))
	counter.SetItem(cross(cur), "feast", 4_000_000)

	// an owner opens a tab for an agent and adds the shop as a payee
	testing.SetRealm(testing.NewUserRealm(owner))
	send(10_000_000)
	id := bartab.OpenTab(cross(cur), agent, 1_000_000, 2_500_000, 3600, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "shop", shop)

	at(t0 + 10)
	ask(cur, agent, id, "espresso") // new payee: still in its hold period
	at(t0 + 3700)
	ask(cur, agent, id, "espresso")
	ask(cur, agent, id, "feast") // above the per-payment cap
	ask(cur, thief, id, "espresso")
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Freeze(cross(cur), id) // the owner's pause switch
	ask(cur, agent, id, "espresso")

	// the counter only asked: nothing was paid or written to the tab
	println("balance", bartab.Balance(id), "last", bartab.LastDecision(id))
	out := counter.Render("")
	println(strings.Contains(out, "| deny:frozen |"), strings.Contains(out, "| hold:over-per-payment |"))
}

// Output:
// espresso hold:payee-hold
// espresso allow
// feast hold:over-per-payment
// espresso deny:not-tab-agent
// espresso deny:frozen
// balance 10000000 last freeze frozen 0
// true true
