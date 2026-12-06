#!/usr/bin/env bash
# Build the gno CLI from a tagged gno release, and refuse to build anything else.
#   scripts/ci_build_gno.sh <tag> <commit sha the tag must point at> <dest dir>
# Clones the tag (shallow), checks that it resolves to the pinned commit (a moved tag fails the build), builds
# gnovm/cmd/gno into <dest>/bin/gno and prints GNO=... and GNOROOT=... lines (CI appends them to $GITHUB_ENV).
# GNO_SRC_URL overrides the clone source (used to replay CI locally from an existing clone).
set -euo pipefail
tag=${1:?tag}; sha=${2:?commit sha}; dest=${3:?dest dir}
url=${GNO_SRC_URL:-https://github.com/gnolang/gno}
case "$tag" in v[0-9]*.[0-9]*.[0-9]*) ;; *) echo "ci_build_gno: not a release tag: $tag" >&2; exit 2;; esac
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "ci_build_gno: sha must be 40 hex chars" >&2; exit 2; }
if [ ! -d "$dest/.git" ]; then
  git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$tag" "$url" "$dest" >&2
fi
got=$(git -C "$dest" rev-parse HEAD)
if [ "$got" != "$sha" ]; then
  echo "ci_build_gno: $tag resolves to $got, expected $sha: refusing to build" >&2; exit 3
fi
(cd "$dest" && go build -trimpath -o "$dest/bin/gno" ./gnovm/cmd/gno) >&2
echo "GNO=$dest/bin/gno"
echo "GNOROOT=$dest"
