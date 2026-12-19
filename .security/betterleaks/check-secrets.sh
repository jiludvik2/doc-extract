#!/bin/sh
# Run from any directory within the target Git checkout.
set -eu

case "${1-}" in
    staged|history) ;;
    *) echo "Usage: check-secrets.sh staged|history" >&2; exit 2 ;;
esac
[ "$#" -eq 1 ] || { echo "Unexpected arguments" >&2; exit 2; }

mode=$1
scanner=${BETTERLEAKS_BIN:-betterleaks}
required_version=1.10.1
version=$("$scanner" version) || { echo "Betterleaks is unavailable" >&2; exit 2; }
[ "$version" = "$required_version" ] || {
    echo "Betterleaks $required_version required; installed: $version" >&2
    exit 2
}
config_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
config="$config_dir/betterleaks.toml"
"$scanner" config check "$config" >/dev/null
root=$(git rev-parse --show-toplevel)
cd "$root"

# Explicit config and flags take precedence over inherited scanner configuration.
set -- git "$root" --config "$config" --redact=100 --validation=false \
    --ignore-gitleaks-allow --no-banner --no-color
if [ "$mode" = staged ]; then
    exec "$scanner" "$@" --pre-commit --staged </dev/null
fi
# All reachable local history is deliberately conservative, including new branches.
exec "$scanner" "$@" --log-opts='--all HEAD' </dev/null
