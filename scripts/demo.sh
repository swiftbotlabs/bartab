#!/usr/bin/env bash
# Bar Tab demo: one owner, one agent, two payees, every rule once. Prints each decision, then the tab page.
#
#   REMOTE=127.0.0.1:26657 CHAINID=dev PKG=gno.land/r/<ns>/bartab OWNER=bartab-owner AGENT=bartab-agent \
#   BREWERY=g1... BARD=g1... STRANGER=g1... HOLD=60 ./demo.sh
#
# Keys OWNER and AGENT must exist in the gnokey keybase (GNOHOME or ~/.config/gno). PASS_OWNER / PASS_AGENT: optional files
# holding each key's password (dev keys only); without them gnokey asks. Testnet: REMOTE=https://rpc.onyx.testnets.gno.land:443 CHAINID=onyx-1.
set -euo pipefail
: "${REMOTE:?}" "${CHAINID:?}" "${PKG:?}" "${OWNER:?}" "${AGENT:?}" "${BREWERY:?}" "${BARD:?}" "${STRANGER:?}"
HOLD=${HOLD:-60}
U=${UNIT:-1000000}   # 1 "unit" in ugnot; UNIT=100000 runs the same story at a tenth of the size (testnet faucet)
u() { echo $(( U * $1 / 10 )); }   # u 4 = 0.4 unit
GNOKEY=${GNOKEY:-gnokey}
HOMEARG=(); [ -n "${GNOHOME:-}" ] && HOMEARG=(-home "$GNOHOME")
FEE=${FEE:-20000ugnot}; GAS=${GAS:-15000000}   # onyx-1: 1 ugnot per 1000 gas; orders use ~6-8M gas
RUN=$(date -u +%H%M%S)   # makes idempotency keys unique per demo run

call() { # call <key> <func> [send] -- args...
  local key=$1 fn=$2 send=$3; shift 4
  local a=(); for x in "$@"; do a+=(-args "$x"); done
  local s=(); [ -n "$send" ] && s=(-send "$send")
  local pass=""; [ "$key" = "$OWNER" ] && pass=${PASS_OWNER:-}; [ "$key" = "$AGENT" ] && pass=${PASS_AGENT:-}
  local cmd=("$GNOKEY" maketx call "${HOMEARG[@]}" -pkgpath "$PKG" -func "$fn" "${a[@]}" "${s[@]}" \
             -gas-fee "$FEE" -gas-wanted "$GAS" -broadcast -chainid "$CHAINID" -remote "$REMOTE")
  if [ -n "$pass" ]; then cmd+=(-insecure-password-stdin "$key"); out=$("${cmd[@]}" < "$pass" 2>&1) || { echo "$out"; return 1; }
  else cmd+=("$key"); out=$("${cmd[@]}" 2>&1) || { echo "$out"; return 1; }; fi
  # the realm's return value is the first line, e.g. ("allow" string)
  echo "$out" | grep -m1 -E '^\(.* [a-z0-9]+\)$' | sed -E 's/^\((.*) [a-z0-9]+\)$/\1/; s/^"//; s/"$//' || true
}
step() { printf '\n== %s\n' "$*"; }

AGENT_ADDR=$("$GNOKEY" list "${HOMEARG[@]}" | awk -v k="$AGENT" '$2==k {gsub(/addr: /,""); for(i=1;i<=NF;i++) if ($i ~ /^g1/) print $i}' | head -1)
: "${AGENT_ADDR:?agent key not found}"

step "Owner opens a tab of $(u 100) ugnot: $(u 10) per payment, $(u 25) a day, ${HOLD}s payee hold"
TAB=$(call "$OWNER" OpenTab $(u 100)ugnot -- "$AGENT_ADDR" $(u 10) $(u 25) "$HOLD" 0); echo "tab $TAB"
step "Owner adds two payees"
call "$OWNER" SetPayee "" -- "$TAB" brewery "$BREWERY" >/dev/null && echo "brewery added"
call "$OWNER" SetPayee "" -- "$TAB" bard "$BARD" >/dev/null && echo "bard added"
step "Agent orders from a payee added a moment ago"
R=$(call "$AGENT" Order "" -- "$TAB" "$BREWERY" $(u 4) "first keg" "$RUN-k1"); echo "$R"; H_KEG=$(echo "$R" | cut -d: -f2)
echo "(waiting out the ${HOLD}s payee hold)"; sleep $((HOLD + 5))
step "Same order after the hold"
call "$AGENT" Order "" -- "$TAB" "$BREWERY" $(u 4) "keg" "$RUN-k2"
step "Agent retries the same order (same idempotency key)"
call "$AGENT" Order "" -- "$TAB" "$BREWERY" $(u 4) "keg" "$RUN-k2"
step "Agent tries to pay an address that is not a payee"
call "$AGENT" Order "" -- "$TAB" "$STRANGER" $(u 1) "tip?" "$RUN-k3"
step "Agent orders $(u 15) ugnot, over the per-payment cap"
R=$(call "$AGENT" Order "" -- "$TAB" "$BARD" $(u 15) "ballad" "$RUN-k4"); echo "$R"; H_BALLAD=$(echo "$R" | cut -d: -f2)
step "The bard's address is swapped (the invoice-fraud move)"
call "$OWNER" SetPayee "" -- "$TAB" bard "$STRANGER" >/dev/null && echo "bard now points to a new address"
call "$AGENT" Order "" -- "$TAB" "$STRANGER" $(u 1) "ballad deposit" "$RUN-k5"
step "Owner approves the over-cap hold to the OLD bard address"
call "$OWNER" Approve "" -- "$TAB" "$H_BALLAD"
step "Owner approves the first keg"
call "$OWNER" Approve "" -- "$TAB" "$H_KEG"
step "Owner hits Freeze"
call "$OWNER" Freeze "" -- "$TAB" >/dev/null && echo "frozen"
call "$AGENT" Order "" -- "$TAB" "$BREWERY" 1 "one more" "$RUN-k6"
step "The tab page (gnoweb: /r/${PKG#gno.land/r/}:tab/$TAB)"
"$GNOKEY" query vm/qrender --data "$PKG:tab/$TAB" -remote "$REMOTE" | sed '1,2d' | head -60
