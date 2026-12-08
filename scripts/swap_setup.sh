#!/usr/bin/env bash
# Owner side of the token-tab demo on a live chain (onyx-1 by default): wrap GNOT as wugnot, approve the realm, open a wugnot tab
# for the agent, add the Gnoswap router as a payee, allow buying GNS. Prints the tab id. Each step reads its answer back.
#   PKG=gno.land/r/<ns>/bartabv4 OWNER=<owner key> AGENT_ADDR=g1... PASS_OWNER=<pw file> scripts/swap_setup.sh
# Defaults: AMOUNT=5000000 (5 wugnot), PER=1000000, DAILY=3000000, HOLD=60 s, SLIP=100 bps, BUY=gno.land/r/gnoswap/gns.GNS;
# ALSO=<token key> allows a second token too (v5+ realms: the answers are read back from TabInfo).
set -euo pipefail
: "${PKG:?realm path}" "${OWNER:?owner key}" "${AGENT_ADDR:?agent g1 address}"
REMOTE=${REMOTE:-https://rpc.onyx.testnets.gno.land:443}; CHAINID=${CHAINID:-onyx-1}; GNOKEY=${GNOKEY:-gnokey}
AMOUNT=${AMOUNT:-5000000}; PER=${PER:-1000000}; DAILY=${DAILY:-3000000}; HOLD=${HOLD:-60}; SLIP=${SLIP:-100}
BUY=${BUY:-gno.land/r/gnoswap/gns.GNS}; ALSO=${ALSO:-}; WUG=gno.land/r/gnoland/wugnot.wugnot
FEE=${FEE:-100000ugnot}; GAS=${GAS:-50000000}
call() {  # call <pkgpath> <func> [send] -- args...
  local pkg=$1 fn=$2 send=$3; shift 4
  local a=(); for x in "$@"; do a+=(-args "$x"); done
  "$GNOKEY" maketx call -pkgpath "$pkg" -func "$fn" "${a[@]}" ${send:+-send "$send"} -gas-fee "$FEE" -gas-wanted "$GAS" \
    -broadcast -chainid "$CHAINID" -remote "$REMOTE" ${PASS_OWNER:+-insecure-password-stdin} "$OWNER" < "${PASS_OWNER:-/dev/tty}"
}
q() { "$GNOKEY" query "$1" -data "$2" -remote "$REMOTE" | sed -n '/^data: /,$p' | sed '1s/^data: //'; }
home=$(q vm/qrender "$PKG:")
REALM=$(grep -oE 'approve this realm \(`g1[0-9a-z]{38}`\)' <<<"$home" | grep -oE 'g1[0-9a-z]{38}') || { echo "realm address not on the home page: is $PKG a v4 realm?"; exit 1; }
ROUTER=$(q vm/qrender "gno.land/r/gnoswap/router:" | grep -oE 'Realm address \| `g1[0-9a-z]{38}`' | grep -oE 'g1[0-9a-z]{38}')
[ -n "$ROUTER" ] || { echo "router address not found"; exit 1; }
echo "realm $REALM router $ROUTER"
call gno.land/r/gnoland/wugnot Deposit "${AMOUNT}ugnot" --
call gno.land/r/gnoland/wugnot Approve "" -- "$REALM" "$AMOUNT"
out=$(call "$PKG" OpenTokenTab "" -- "$WUG" "$AMOUNT" "$AGENT_ADDR" "$PER" "$DAILY" "$HOLD" 0); echo "$out"
TAB=$(grep -oE '^\(([0-9]+) int\)' <<<"$out" | grep -oE '[0-9]+') || { echo "OpenTokenTab gave no tab id"; exit 1; }
call "$PKG" SetPayee "" -- "$TAB" gnoswap "$ROUTER"
call "$PKG" AllowSwap "" -- "$TAB" "$BUY" "$SLIP"
[ -z "$ALSO" ] || call "$PKG" AllowSwap "" -- "$TAB" "$ALSO" "$SLIP"
info=$(q vm/qeval "$PKG.TabInfo($TAB)" 2>/dev/null || true)
if grep -qF '\"token\"' <<<"$info"; then  # v5+: TabInfo JSON (qeval escapes its quotes)
  for want in "\\\"token\\\":\\\"$WUG\\\"" "\\\"balance\\\":$AMOUNT" "$BUY" ${ALSO:+"$ALSO"} "\\\"name\\\":\\\"gnoswap\\\""; do
    grep -qF -- "$want" <<<"$info" || { echo "TabInfo is missing $want"; exit 1; }
  done
else  # v4 page
  page=$(q vm/qrender "$PKG:tab/$TAB")
  grep -q "| Unit | $WUG |" <<<"$page" && grep -q "| $BUY | $SLIP bps |" <<<"$page" || { echo "tab page does not show the token or the swap list"; exit 1; }
fi
echo "TAB=$TAB ready: the router payee is usable after $HOLD s"
