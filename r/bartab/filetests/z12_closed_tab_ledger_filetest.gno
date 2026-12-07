// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"chain/banker"
	"strings"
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

// An order on a closed tab is refused AND written to the ledger, like every other refusal (the gap the differential
// test found on 5 Dec: before the fix the realm answered "deny:closed" but the ledger ended at "close").
func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	send(10_000_000)
	id := bartab.OpenTab(cross(cur), agent, 1_000_000, 2_500_000, 0, 0)
	at(t0 + 1)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "brewery", brewery)
	at(t0 + 2)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.Order(cross(cur), id, brewery, 400_000, "keg", ""))
	at(t0 + 3)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.CloseTab(cross(cur), id)
	println(bartab.LastDecision(id))
	at(t0 + 60)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.Order(cross(cur), id, brewery, 300_000, "after close", "k1"))
	println(bartab.LastDecision(id))
	at(t0 + 61)
	testing.SetRealm(testing.NewUserRealm(agent))
	println(bartab.Order(cross(cur), id, brewery, 300_000, "after close", "k1")) // a retry: same answer, nothing new written
	page := bartab.Render("tab/1")
	println("refused lines:", strings.Count(page, "refused: tab closed"))
	ledger := page[strings.Index(page, "## Ledger"):]
	r, c := strings.Index(ledger, "refused: tab closed"), strings.Index(ledger, "**close**")
	println("newest first:", r >= 0 && r < c)
	println("cut off:", strings.Contains(bartab.Render(""), "| 0 | 1 | 0 | 0 | 1 | 0.4 GNOT |"))
	println("brewery", bal(brewery), "owner", bal(owner), "realm", bal(realmA))
}

// Output:
// allow
// close closed 9600000
// deny:closed
// order deny:closed 300000
// deny:closed
// refused lines: 1
// newest first: true
// cut off: true
// brewery 400000 owner 9600000 realm 0
