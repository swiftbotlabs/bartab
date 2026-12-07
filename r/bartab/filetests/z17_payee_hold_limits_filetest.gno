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

// Only the owner changes the payee hold: the agent can't shorten the wait on a payee it wants to pay.
func main(cur realm) {
	testing.SetRealm(testing.NewUserRealm(owner))
	testing.SetOriginSend(chain.Coins{{"ugnot", 1_000_000}})
	id := bartab.OpenTab(cross(cur), agent, 100_000, 500_000, 86400, 0)
	testing.SetOriginSend(nil)
	testing.SetRealm(testing.NewUserRealm(owner))
	bartab.SetPayeeHold(cross(cur), id, 30*86400)
	println("30 days ok")
	testing.SetRealm(testing.NewUserRealm(agent))
	bartab.SetPayeeHold(cross(cur), id, 0)
	println("unreachable")
}

// Output:
// 30 days ok

// Error:
// only the tab's owner can do this
