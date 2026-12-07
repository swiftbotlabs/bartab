#!/usr/bin/env bash
# Owner side of the v5 demo on a live chain (onyx-1 by default): a GNS tab whose agent pays bills in other tokens through
# Gnoswap routes. Approves the realm for GNS, opens the tab, adds the router as a payee, allows buying tUSD (reached through
# wugnot: GNS -> wugnot -> tUSD) and wugnot. Each step reads its answer back from TabInfo. Prints the tab id.
#   PKG=gno.land/r/<ns>/bartabv5 OWNER=<owner key> AGENT_ADDR=g1... PASS_OWNER=<pw file> scripts/route_setup.sh
# Defaults: AMOUNT=10000000 (10 GNS), PER=3000000 (3 GNS), DAILY=6000000 (6 GNS), HOLD=60 s (raised later with SetPayeeHold),
# SLIP=100 bps.
set -euo pipefail
: "${PKG:?realm path}" "${OWNER:?owner key}" "${AGENT_ADDR:?agent g1 address}"
REMOTE=${REMOTE:-https://rpc.onyx.testnets.gno.land:443}; CHAINID=${CHAINID:-onyx-1}; GNOKEY=${GNOKEY:-gnokey}
AMOUNT=${AMOUNT:-10000000}; PER=${PER:-3000000}; DAILY=${DAILY:-6000000}; HOLD=${HOLD:-60}; SLIP=${SLIP:-100}
GNS=gno.land/r/gnoswap/gns.GNS; WUG=gno.land/r/gnoland/wugnot.wugnot
TUSD=${TUSD:-gno.land/r/g14czcnuxrsl9erkuwzh406rc73629rg7swqymqs/tusd.tUSD}
FEE=${FEE:-100000ugnot}; GAS=${GAS:-50000000}
call() {  # call <pkgpath> <func> -- args...
  local pkg=$1 fn=$2; shift 3
  local a=(); for x in "$@"; do a+=(-args "$x"); done
  "$GNOKEY" maketx call -pkgpath "$pkg" -func "$fn" "${a[@]}" -gas-fee "$FEE" -gas-wanted "$GAS" \
    -broadcast -chainid "$CHAINID" -remote "$REMOTE" ${PASS_OWNER:+-insecure-password-stdin} "$OWNER" < "${PASS_OWNER:-/dev/tty}"
}
q() { "$GNOKEY" query "$1" -data "$2" -remote "$REMOTE" | sed -n '/^data: /,$p' | sed '1s/^data: //'; }
home=$(q vm/qrender "$PKG:")
REALM=$(grep -oE 'approve this realm \(`g1[0-9a-z]{38}`\)' <<<"$home" | grep -oE 'g1[0-9a-z]{38}') || { echo "realm address not on the home page"; exit 1; }
ROUTER=$(q vm/qrender "gno.land/r/gnoswap/router:" | grep -oE 'Realm address \| `g1[0-9a-z]{38}`' | grep -oE 'g1[0-9a-z]{38}')
[ -n "$ROUTER" ] || { echo "router address not found"; exit 1; }
echo "realm $REALM router $ROUTER"
call gno.land/r/gnoswap/gns Approve -- "$REALM" "$AMOUNT"
out=$(call "$PKG" OpenTokenTab -- "$GNS" "$AMOUNT" "$AGENT_ADDR" "$PER" "$DAILY" "$HOLD" 0); echo "$out"
TAB=$(grep -oE '^\(([0-9]+) int\)' <<<"$out" | grep -oE '[0-9]+') || { echo "OpenTokenTab gave no tab id"; exit 1; }
call "$PKG" SetPayee -- "$TAB" gnoswap "$ROUTER"
call "$PKG" AllowSwap -- "$TAB" "$TUSD" "$SLIP"
call "$PKG" AllowSwap -- "$TAB" "$WUG" "$SLIP"
info=$(q vm/qeval "$PKG.TabInfo($TAB)")
for want in "\\\"token\\\":\\\"$GNS\\\"" "\\\"balance\\\":$AMOUNT" "$TUSD" "\\\"maxSlipBps\\\":$SLIP" "\\\"name\\\":\\\"gnoswap\\\""; do
  grep -qF -- "$want" <<<"$info" || { echo "TabInfo is missing $want"; exit 1; }
done
echo "TAB=$TAB ready: the router payee is usable after $HOLD s"
