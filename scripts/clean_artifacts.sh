#!/usr/bin/env bash

# Removes old benchmark runs or temporary files, one top-level entry at a time.
# Both modes are dry runs unless --apply is given. Result directories listed in
# results/keep.txt or targeted by a symlink elsewhere under results/ are kept.
#
# Usage:
#   scripts/clean_artifacts.sh results [--older-than <days>] [--apply]
#   scripts/clean_artifacts.sh tmp [--older-than <days>] [--apply]

set -euo pipefail

rootdir=$(cd "$(dirname "$0")/.." && pwd)
cd "$rootdir"

die() {
    echo "error: $*" >&2
    exit 1
}

mode=${1:-}
[ $# -gt 0 ] && shift
case "$mode" in
    results)
        base=results/data
        days=90
        ;;
    tmp)
        base=.tmp
        days=30
        ;;
    *) die 'usage: clean_artifacts.sh results|tmp [--older-than <days>] [--apply]' ;;
esac

apply=false
while [ $# -gt 0 ]; do
    case "$1" in
        -o | --older-than)
            [ $# -ge 2 ] || die '--older-than needs a number of days'
            days=$2
            shift 2
            ;;
        --apply)
            apply=true
            shift
            ;;
        -n | --dry-run)
            apply=false
            shift
            ;;
        *) die "unknown argument: $1" ;;
    esac
done
[[ "$days" =~ ^[0-9]+$ ]] || die "--older-than needs a number of days, got '$days'"
[ -d "$base" ] || {
    echo "[!] no $base directory"
    exit 0
}

declare -A keep=()
if [ "$mode" = results ]; then
    keep_file=results/keep.txt
    if [ -f "$keep_file" ]; then
        while IFS= read -r entry || [ -n "$entry" ]; do
            entry=${entry%%#*}
            entry=${entry#"${entry%%[![:space:]]*}"}
            entry=${entry%"${entry##*[![:space:]]}"}
            [ -n "$entry" ] || continue
            entry=${entry#results/data/}
            entry=${entry%/}
            [[ "$entry" != */* && "$entry" != '.' && "$entry" != '..' ]] ||
                die "$keep_file: entries must name one directory in results/data: '$entry'"
            keep[$entry]=1
        done <"$keep_file"
    fi
    while read -r link; do
        target=$(readlink -f "$link" || true)
        case "$target" in
            "$rootdir"/results/data/*)
                name=${target#"$rootdir"/results/data/}
                [[ "$name" == */* ]] || keep[$name]=1
                ;;
        esac
    done < <(find results -path results/data -prune -o -type l -print)
fi

$apply || echo '[dry-run] pass --apply to remove the listed entries'
for entry in "$base"/* "$base"/.[!.]* "$base"/..?*; do
    [ -e "$entry" ] || [ -L "$entry" ] || continue
    name=$(basename "$entry")
    if [ "$mode" = results ] && [ -n "${keep[$name]:-}" ]; then
        echo "[keep] $entry"
        continue
    fi
    # A directory's own mtime misses files added or edited below it.
    [ -z "$(find "$entry" -xdev -newermt "$days days ago" -print -quit 2>/dev/null)" ] || continue
    size=$(du -sh "$entry" | cut -f1)
    echo "[-] $entry ($size)"
    $apply && rm -rf -- "$entry"
done
