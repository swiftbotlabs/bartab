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
	thief   = testutils.TestAddress("thief")
	realmA  = chain.PackageAddress("gno.land/r/barkeep/bartab")
	router  = chain.PackageAddress("gno.land/r/gnoswap/router")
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
	testing.IssueCoins(realmA, coins)
	testing.SetOriginSend(coins)
}

func ans(kind, reason string) string {
	if reason == "" {
		return kind
	}
	return kind + ":" + reason
}

// same asks Check first, then places the same order, and prints both: they must agree, and Check must change nothing.
func same(cur realm, id int, to address, amount int64, label string) {
	before := bartab.LastDecision(id)
	bal := bartab.Balance(id)
	k, r := bartab.Check(id, agent, to, amount)
	if bartab.LastDecision(id) != before || bartab.Balance(id) != bal {
		panic("Check changed the tab")
	}
	testing.SetRealm(testing.NewUserRealm(agent))
	got := bartab.Order(cross(cur), id, to, amount, label, "")
	// an order that is held answers hold:<id>:<reason>; compare kind and reason only
	if len(got) > 5 && got[:5] == "hold:" {
		for i := 5; i < len(got); i++ {
			if got[i] == ':' {
				got = "hold:" + got[i+1:]
				break
			}
		}
	}
	println(label, "check="+ans(k, r), "order="+got)
}

func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	send(10_000_000)
	id := bartab.OpenTab(cross(cur), agent, 1_000_000, 2_500_000, 3600, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "brewery", brewery)

	k, r := bartab.Check(99, agent, brewery, 1)
	println("no tab", ans(k, r))
	k, r = bartab.Check(id, thief, brewery, 1)
	println("stranger", ans(k, r))

	at(t0 + 10)
	same(cur, id, brewery, 500_000, "new-payee")
	at(t0 + 3700)
	same(cur, id, brewery, 500_000, "after-hold")
	same(cur, id, brewery, 1_500_000, "big")
	same(cur, id, thief, 10, "unknown")
	same(cur, id, brewery, 0, "zero")
	same(cur, id, brewery, 900_000, "fits")
	same(cur, id, brewery, 1_000_000, "fits2")
	same(cur, id, brewery, 200_000, "over-day")

	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Freeze(cross(cur), id)
	println("paused", bartab.Paused(id))
	same(cur, id, brewery, 10, "frozen")
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.Unfreeze(cross(cur), id)
	println("paused", bartab.Paused(id))
	same(cur, id, brewery, 10, "unfrozen")
	same(cur, id, router, 10, "router")

	// fill the owner's queue: 20 orders over the per-payment cap wait for the owner; the next one is refused
	for i := 0; i < 20; i++ {
		testing.SetRealm(testing.NewUserRealm(agent))
		bartab.Order(cross(cur), id, brewery, 1_500_000, "big", "")
	}
	same(cur, id, brewery, 1_500_000, "queue-full")
	same(cur, id, brewery, 10, "small-still-ok")

	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.CloseTab(cross(cur), id)
	same(cur, id, brewery, 10, "closed")
}

// Output:
// no tab deny:no-such-tab
// stranger deny:not-tab-agent
// new-payee check=hold:payee-hold order=hold:payee-hold
// after-hold check=allow order=allow
// big check=hold:over-per-payment order=hold:over-per-payment
// unknown check=deny:unknown-payee order=deny:unknown-payee
// zero check=deny:bad-amount order=deny:bad-amount
// fits check=allow order=allow
// fits2 check=allow order=allow
// over-day check=hold:over-daily-cap order=hold:over-daily-cap
// paused true
// frozen check=deny:frozen order=deny:frozen
// paused false
// unfrozen check=allow order=allow
// router check=deny:router-is-for-swaps order=deny:router-is-for-swaps
// queue-full check=deny:too-many-pending order=deny:too-many-pending
// small-still-ok check=allow order=allow
// closed check=deny:closed order=deny:closed
