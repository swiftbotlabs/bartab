// PKGPATH: gno.land/r/test
package test

import (
	"chain"
	"testing"

	"gno.land/p/nt/testutils/v0"
	"gno.land/r/barkeep/bartab"
)

var (
	owner = testutils.TestAddress("owner")
	agent = testutils.TestAddress("agent")
)

// The payee hold is at most 30 days: a longer one is refused, so a typo can't lock a tab's payees for years.
func main(cur realm) {
	testing.SetRealm(testing.NewUserRealm(owner))
	testing.SetOriginSend(chain.Coins{{"ugnot", 1_000_000}})
	id := bartab.OpenTab(cross(cur), agent, 100_000, 500_000, 60, 0)
	testing.SetOriginSend(nil)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayeeHold(cross(cur), id, 30*86400+1)
	println("unreachable")
}

// Error:
// payee hold must be 0..2592000 seconds (30 days)
