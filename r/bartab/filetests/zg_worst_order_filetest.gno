// PKGPATH: gno.land/r/test
package test

// Worst case for one tab (docs/GAS.md, "Worst case at the limits"): 32 payees with 32-character names, 20 held orders with
// 64-character memos and retry keys, and a refused 21st. STEP below is what this file measures on top of zg_worst_setup.

import (
	"chain"
	"strconv"
	"strings"
	"testing"
	"time"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
)

var (
	owner  = testutils.TestAddress("owner")
	agent  = testutils.TestAddress("agent")
	realmA = chain.PackageAddress("gno.land/r/barkeep/bartab")
	t0     = int64(1_764_158_400) // 2025-11-26 12:00 UTC
)

func at(t int64) {
	ctx := testing.GetContext()
	ctx.Time = time.Unix(t, 0)
	ctx.OriginSend = nil
	testing.SetContext(ctx)
}

func main(cur realm) {
	at(t0)
	testing.SetRealm(testing.NewUserRealm(owner))
	coins := chain.Coins{{"ugnot", 10_000_000}}
	testing.IssueCoins(realmA, coins)
	testing.SetOriginSend(coins)
	id := bartab.OpenTab(cross(cur), agent, 1_000, 2_500, 3600, 0)
	at(t0 + 1)
	var last address
	for i := 0; i < 32; i++ {
		last = testutils.TestAddress("payee" + strconv.Itoa(i))
		name := "p" + strconv.Itoa(100+i) + strings.Repeat("x", 28)
		testing.SetRealm(testing.NewUserRealm(owner))
		bartab.SetPayee(cross(cur), id, name, last)
	}
	at(t0 + 7200) // payee holds over
	memo := strings.Repeat("m", 64)
	for i := 0; i < 21; i++ {
		testing.SetRealm(testing.NewUserRealm(agent))
		bartab.Order(cross(cur), id, last, 5_000, memo, strings.Repeat("k", 60)+strconv.Itoa(1000+i)) // over the cap: held, the 21st refused
	}
	testing.SetRealm(testing.NewUserRealm(agent))
	bartab.Order(cross(cur), id, last, 900, memo, strings.Repeat("k", 64)) // STEP: a paid order to the 32nd payee
	println(bartab.LastDecision(id))
}

// Output:
// order allow 900
