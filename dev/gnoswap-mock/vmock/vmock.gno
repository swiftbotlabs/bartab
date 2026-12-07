// Package vmock is a TEST-ONLY stand-in for a Gnoswap router implementation, used by bartab's local tests. It is never
// deployed. It registers through Gnoswap's own router proxy (gno.land/r/gnoswap/router, fetched read-only from onyx-1 by
// scripts/fetch_gnoswap.sh), so bartab's code path is the live one: bartab approves the router proxy's address, calls the
// proxy, the input is pulled with TransferFrom by the proxy's realm, and the output goes to the caller.
//
// Price: each pool gives out = in * rate / 1000 (rate for a pool into MGNS, usdRate for a pool into MUSD), minus nothing.
// SetRate moves the MGNS price, so tests can make a quote go stale. ExactInSwapRoute runs multi-pool routes (in:a:fee*POOL*a:b:fee).
package vmock

import (
	"strconv"
	"strings"
	"time"

	"gno.land/p/nt/grc20/v0"
	"gno.land/r/gnoswap/router"
	"gno.land/r/nt/grc20reg/v0"
)

var (
	Token *grc20.Token // the mock output token, "MGNS"
	adm   *grc20.PrivateLedger
	USD   *grc20.Token // a second mock output token, "MUSD", reached through MGNS
	uadm  *grc20.PrivateLedger
	usdRate int64 = 236 // MUSD per 1000 MGNS
	rate  int64 = 4172 // per 1000 input units, about the live wugnot -> GNS quote on 2026-12-07
	Swaps int
)

func init(cur realm) {
	Token, adm = grc20.NewToken("mock GNS", "MGNS", 6, 0, cur)
	grc20reg.Register(cross(cur), Token, "")
	USD, uadm = grc20.NewToken("mock USD", "MUSD", 6, 0, cur)
	grc20reg.Register(cross(cur), USD, "")
	router.RegisterInitializer(cross(cur), func(_ int, rlm realm, st router.IRouterStore) router.IRouter {
		return &mock{}
	})
}

// SetRate changes the mock price (test helper).
func SetRate(cur realm, r int64) { rate = r }

// MintTo gives test tokens away (test helper).
func MintTo(cur realm, to address, amount int64) { check(adm.Mint(to, amount)) }

type mock struct{}

func check(err error) {
	if err != nil {
		panic(err.Error())
	}
}

func atoi(s string) int64 {
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil || n <= 0 {
		panic("mock: bad amount " + s)
	}
	return n
}

const (
	mgns = "gno.land/r/gnoswap/router/vmock.MGNS"
	musd = "gno.land/r/gnoswap/router/vmock.MUSD"
)

func quote(in, out, route string, amount int64) int64 {
	segs := strings.Split(route, "*POOL*")
	if len(segs) > 3 {
		panic("mock: at most 3 pools")
	}
	cur := in
	for _, sg := range segs {
		parts := strings.Split(sg, ":")
		if len(parts) != 3 || parts[0] != cur {
			panic("mock: route must chain <in>:<out>:<fee>")
		}
		switch parts[1] {
		case mgns:
			amount = amount * rate / 1000
		case musd:
			if cur != mgns {
				panic("mock: no pool into MUSD from " + cur)
			}
			amount = amount * usdRate / 1000
		default:
			panic("mock: no pool into " + parts[1])
		}
		cur = parts[1]
	}
	if cur != out {
		panic("mock: route ends at " + cur + ", not " + out)
	}
	return amount
}

func payOut(token string, to address, amount int64) {
	if token == musd {
		check(uadm.Mint(to, amount))
		return
	}
	check(adm.Mint(to, amount))
}

// Multi records the last multi-pool route the mock ran (test helper).
var Multi string

func (m *mock) ExactInSingleSwapRoute(_ int, rlm realm, inputToken string, outputToken string, amountIn string, routeArr string, amountOutMin string, sqrtPriceLimitX96 string, deadline int64, referrer string) (string, string) {
	if !rlm.IsCurrent() {
		panic("mock: spoofed realm")
	}
	if deadline < time.Now().Unix() {
		panic("mock: expired")
	}
	if outputToken != mgns {
		panic("mock: only MGNS output on one pool")
	}
	if strings.Contains(routeArr, "*POOL*") {
		panic("mock: a single swap takes one pool")
	}
	amt := atoi(amountIn)
	out := quote(inputToken, outputToken, routeArr, amt)
	if out < atoi(amountOutMin) {
		panic("mock: slippage: out " + strconv.FormatInt(out, 10) + " < min " + amountOutMin)
	}
	caller := rlm.Previous().Address()
	// Same allowance direction as the live router: the caller approved the router PROXY, which pulls the input.
	grc20reg.TransferFrom(0, rlm, inputToken, caller, rlm.Address(), amt)
	payOut(outputToken, caller, out)
	Swaps++
	return strconv.FormatInt(amt, 10), strconv.FormatInt(out, 10)
}

func (m *mock) DrySwapRoute(inputToken, outputToken, specifiedAmount, swapTypeStr, strRouteArr, quoteArr, tokenAmountLimit string) (string, string, error) {
	amt := atoi(specifiedAmount)
	return specifiedAmount, strconv.FormatInt(quote(inputToken, outputToken, strRouteArr, amt), 10), nil
}

func (m *mock) ExactInSwapRoute(_ int, rlm realm, inputToken string, outputToken string, amountIn string, routeArr string, quoteArr string, amountOutMin string, deadline int64, referrer string) (string, string) {
	if !rlm.IsCurrent() {
		panic("mock: spoofed realm")
	}
	if deadline < time.Now().Unix() {
		panic("mock: expired")
	}
	if quoteArr != "100" {
		panic("mock: one route, quote 100")
	}
	amt := atoi(amountIn)
	out := quote(inputToken, outputToken, routeArr, amt)
	if out < atoi(amountOutMin) {
		panic("mock: slippage: out " + strconv.FormatInt(out, 10) + " < min " + amountOutMin)
	}
	caller := rlm.Previous().Address()
	grc20reg.TransferFrom(0, rlm, inputToken, caller, rlm.Address(), amt)
	payOut(outputToken, caller, out)
	Swaps++
	Multi = routeArr
	return strconv.FormatInt(amt, 10), strconv.FormatInt(out, 10)
}
func (m *mock) ExactOutSwapRoute(_ int, rlm realm, inputToken string, outputToken string, amountOut string, routeArr string, quoteArr string, amountInMax string, deadline int64, referrer string) (string, string) {
	panic("mock: not supported")
}
func (m *mock) ExactOutSingleSwapRoute(_ int, rlm realm, inputToken string, outputToken string, amountOut string, routeArr string, amountInMax string, sqrtPriceLimitX96 string, deadline int64, referrer string) (string, string) {
	panic("mock: not supported")
}
func (m *mock) SwapCallback(_ int, rlm realm, token0Path string, token1Path string, amount0Delta int64, amount1Delta int64, payer address) error {
	panic("mock: not supported")
}
func (m *mock) GetSwapFee() uint64                         { return 0 }
func (m *mock) SetSwapFee(_ int, rlm realm, fee uint64)    { panic("mock: not supported") }
func (m *mock) GetPendingProtocolFees() map[string]int64   { return map[string]int64{} }
func (m *mock) Render(path string) string                  { return "mock router" }

func Render(path string) string { return "test-only mock Gnoswap router" }
