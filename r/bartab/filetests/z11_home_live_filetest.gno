// PKGPATH: gno.land/r/test
package test

import (
	"chain"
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
	testing.IssueCoins(realmA, coins)
	testing.SetOriginSend(coins)
}

// The front page opens on the newest tab's last decisions (paid, held, refused), above the explainer; an empty bar has no live block.
func main(cur realm) {
	at(t0)
	println("empty:", strings.Contains(bartab.Render(""), "Live on this realm now"))
	testing.SetRealm(testing.NewUserRealm(owner))
	send(10_000_000)
	id := bartab.OpenTab(cross(cur), agent, 1_000_000, 2_500_000, 0, 0)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayee(cross(cur), id, "brewery", brewery)
	at(t0 + 10)
	testing.SetRealm(testing.NewUserRealm(agent))
	bartab.Order(cross(cur), id, brewery, 400_000, "", "a keg")
	bartab.Order(cross(cur), id, brewery, 1_500_000, "", "")
	bartab.Order(cross(cur), id, thief, 100_000, "", "")
	out := bartab.Render("")
	live, how := strings.Index(out, "## Live on this realm now"), strings.Index(out, "## How it works")
	println("live block first:", live > 0 && live < how)
	block := out[live:how]
	println("paid:", strings.Contains(block, "paid"), "held:", strings.Contains(block, "held"), "refused:", strings.Contains(block, "refused"))
	println("waiting:", strings.Contains(block, "1 waiting for the owner"), "links tab:", strings.Contains(block, ":tab/1)"))
	println("lines:", strings.Count(block, "\n- `"))
}

// Output:
// empty: false
// live block first: true
// paid: true held: true refused: true
// waiting: true links tab: true
// lines: 5
