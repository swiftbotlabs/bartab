#!/usr/bin/env bash
# Deploy spendpolicy + bartab (and pocket, and counter: the shop realm that calls bartab.Check) under a namespace you control (your g1 address, or a name registered to it).
#   NS=g1... KEY=bartab-owner ./deploy.sh            (testnet onyx-1 by default)
#   PKGS="r/pocket" ... to deploy only some packages (spendpolicy must already be live under NS)
#   SUFFIX=v2 deploys under new paths (p/NS/spendpolicyv2, r/NS/bartabv2, r/NS/pocketv2, r/NS/counterv2): realms are immutable, so a new version needs a new path
#   REMOTE=... CHAINID=... to target another chain; GNOHOME=<keybase dir>; PASS=<password file> (dev keys only). DRY=1 only builds + tests the renamed copy.
set -euo pipefail
: "${NS:?namespace (your g1 address)}" "${KEY:?gnokey key name}"
REMOTE=${REMOTE:-https://rpc.onyx.testnets.gno.land:443}; CHAINID=${CHAINID:-onyx-1}
GNO=${GNO:-gno}; GNOKEY=${GNOKEY:-gnokey}
SRC=$(cd "$(dirname "$0")/.." && pwd); OUT=$(mktemp -d)/bartab
mkdir -p "$OUT"; cp -r "$SRC/p" "$SRC/r" "$SRC/dev" "$SRC/gnowork.toml" "$OUT/"   # dev/: the test-only Gnoswap router mock (never deployed)
grep -rl 'barkeep' "$OUT" | xargs sed -i "s#gno.land/p/barkeep/#gno.land/p/$NS/#g; s#gno.land/r/barkeep/#gno.land/r/$NS/#g; s#p/barkeep/#p/$NS/#g"
if grep -rn 'barkeep/' "$OUT" --include=*.gno --include=*.toml; then echo "namespace left behind"; exit 1; fi
SUFFIX=${SUFFIX:-}
if [ -n "$SUFFIX" ]; then
  [[ "$SUFFIX" =~ ^[a-z0-9]+$ ]] || { echo "SUFFIX must be lowercase letters/digits"; exit 1; }
  # imports keep the package's own name as an explicit identifier (gno requires it when the path's last element differs)
  grep -rl "$NS/" "$OUT" | xargs sed -i -E "s#^(\s*|import\s+)\"(gno\.land/[pr]/$NS/)(spendpolicy|bartab|pocket|counter)\"#\1\3 \"\2\3$SUFFIX\"#"
  grep -rl "$NS/" "$OUT" | xargs sed -i -E "s#(gno\.land/[pr]/$NS/)(spendpolicy|bartab|pocket|counter)([\"/])#\1\2$SUFFIX\3#g"
  if grep -rnE "gno\.land/[pr]/$NS/(spendpolicy|bartab|pocket|counter)[\"/]" "$OUT" --include=*.gno --include=*.toml; then echo "old path left behind"; exit 1; fi  # gno >= 1.8 (onyx runs vm v1.8.1-rc.1) requires the package name to equal the last path element
  for d in p/spendpolicy r/bartab r/pocket r/counter; do
    n=${d#*/}; sed -i -E "s/^package $n(_test)?\b/package $n$SUFFIX\1/" "$OUT/$d"/*.gno
  done
fi
# every deployed package's name must equal the last element of its module path (checked here, since gno 1.7.1 does not)
for d in p/spendpolicy r/bartab r/pocket r/counter; do
  mod=$(sed -nE 's/^module = "(.*)"/\1/p' "$OUT/$d/gnomod.toml"); want=${mod##*/}
  for g in "$OUT/$d"/*.gno; do
    got=$(sed -nE 's/^package ([A-Za-z0-9_]+).*/\1/p' "$g" | head -1)
    [ "$got" = "$want" ] || [ "$got" = "${want}_test" ] || { echo "PACKAGE NAME MISMATCH: $g is '$got', path wants '$want': not deploying"; exit 1; }
  done
done
echo "package names match their paths"
(cd "$OUT/p/spendpolicy" && "$GNO" test .) && (cd "$OUT/r/bartab" && "$GNO" test .) && (cd "$OUT/r/pocket" && "$GNO" test .) && (cd "$OUT/r/counter" && "$GNO" test .) || { echo "TESTS FAILED on the renamed copy: not deploying"; exit 1; }
echo "renamed copy tested: $OUT"
# Ship the code, not the tests: the tests ran above and live in the repo. sequences_data_test.gno alone is 963 KB, and onyx's RPC
# refuses an addpkg body that large ("request body too large"). Then check every package's payload before anything is sent.
find "$OUT" \( -name '*_test.gno' -o -name '*_filetest.gno' \) -delete; find "$OUT" -type d -name filetests -empty -delete
MAXKB=${MAXKB:-200}
for pkg in ${PKGS:-p/spendpolicy r/bartab r/pocket r/counter}; do
  kb=$(du -sk "$OUT/$pkg" | cut -f1); echo "payload $pkg: ${kb} KB"
  [ "$kb" -le "$MAXKB" ] || { echo "PAYLOAD TOO LARGE: $pkg is ${kb} KB (max ${MAXKB} KB): not deploying"; exit 1; }
  ls "$OUT/$pkg"/*.gno >/dev/null 2>&1 || { echo "no .gno files left in $pkg: not deploying"; exit 1; }
done
[ -n "${DRY:-}" ] && exit 0
HOMEARG=(); [ -n "${GNOHOME:-}" ] && HOMEARG=(-home "$GNOHOME")
for pkg in ${PKGS:-p/spendpolicy r/bartab r/pocket r/counter}; do
  kind=${pkg%%/*}; name=${pkg#*/}
  "$GNOKEY" maketx addpkg "${HOMEARG[@]}" -pkgpath "gno.land/$kind/$NS/$name$SUFFIX" -pkgdir "$OUT/$pkg" \
    -gas-fee 100000ugnot -gas-wanted 80000000 -max-deposit 10000000ugnot \
    -broadcast -chainid "$CHAINID" -remote "$REMOTE" ${PASS:+-insecure-password-stdin} "$KEY" < "${PASS:-/dev/tty}"
done
echo "check: $GNOKEY query vm/qrender --data gno.land/r/$NS/bartab$SUFFIX: -remote $REMOTE"
