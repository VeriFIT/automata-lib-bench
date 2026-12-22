#!/usr/bin/env bash

# Fetches or reports the pinned repositories without advancing their checkouts.
# The two mutation commands affect exactly the submodule or mata parser pins named.
#
# Usage:
#   scripts/update_repos.sh fetch
#   scripts/update_repos.sh status
#   scripts/update_repos.sh bump-submodule <path> <rev>
#   scripts/update_repos.sh pin-parsing-mata <rev>

set -euo pipefail

die() {
    echo "error: $*" >&2
    exit 1
}

rootdir=$(cd "$(dirname "$0")/.." && pwd)
cd "$rootdir"

submodule_paths() {
    git config --file .gitmodules --get-regexp '^submodule\..*\.path$' | while read -r _ path; do
        printf '%s\n' "$path"
    done
}

require_submodule() {
    local wanted=$1 path
    while read -r path; do
        [ "$path" != "$wanted" ] || return 0
    done < <(submodule_paths)
    die "'$wanted' is not a submodule path from .gitmodules"
}

upstream_branch() {
    local path=$1 name branch remote head
    name=$(git config --file .gitmodules --get-regexp '^submodule\..*\.path$' |
        awk -v path="$path" '$2 == path { sub(/^submodule\./, "", $1); sub(/\.path$/, "", $1); print $1 }')
    branch=$(git config --file .gitmodules --get "submodule.$name.branch" || true)
    if [ -n "$branch" ]; then
        printf 'origin/%s\n' "$branch"
        return
    fi
    head=$(git -C "$path" symbolic-ref --quiet --short refs/remotes/origin/HEAD || true)
    if [ -n "$head" ]; then
        printf '%s\n' "$head"
        return
    fi
    for remote in main master; do
        if git -C "$path" rev-parse --verify --quiet "refs/remotes/origin/$remote" >/dev/null; then
            printf 'origin/%s\n' "$remote"
            return
        fi
    done
    return 1
}

fetch_all() {
    echo "[fetch] ."
    git fetch --all --tags --prune
    while read -r path; do
        [ -e "$path/.git" ] || die "$path is not initialized; run 'git submodule update --init --recursive'"
        echo "[fetch] $path"
        git -C "$path" fetch --all --tags --prune
    done < <(submodule_paths)
}

status_all() {
    local path recorded current upstream counts behind ahead
    while read -r path; do
        [ -e "$path/.git" ] || {
            printf '%-40s %s\n' "$path" 'not initialized'
            continue
        }
        recorded=$(git rev-parse "HEAD:$path")
        current=$(git -C "$path" rev-parse HEAD)
        if ! upstream=$(upstream_branch "$path"); then
            printf '%-40s recorded=%s checked-out=%s upstream=unknown\n' \
                "$path" "${recorded:0:12}" "${current:0:12}"
            continue
        fi
        if ! git -C "$path" cat-file -e "$recorded^{commit}" 2>/dev/null ||
            ! git -C "$path" rev-parse --verify --quiet "$upstream^{commit}" >/dev/null; then
            printf '%-40s recorded=%s checked-out=%s upstream=%s (unfetched)\n' \
                "$path" "${recorded:0:12}" "${current:0:12}" "$upstream"
            continue
        fi
        counts=$(git -C "$path" rev-list --left-right --count "$recorded...$upstream")
        ahead=${counts%%[[:space:]]*}
        behind=${counts##*[[:space:]]}
        printf '%-40s recorded=%s checked-out=%s upstream=%s ahead=%s behind=%s\n' \
            "$path" "${recorded:0:12}" "${current:0:12}" "$upstream" "$ahead" "$behind"
    done < <(submodule_paths)
}

bump_submodule() {
    local path=$1 rev=$2 old new
    require_submodule "$path"
    [ -e "$path/.git" ] || die "$path is not initialized; run 'git submodule update --init --recursive'"
    [ -z "$(git -C "$path" status --porcelain --untracked-files=no)" ] ||
        die "$path has tracked local changes; commit or stash them first"
    old=$(git -C "$path" rev-parse HEAD)
    new=$(git -C "$path" rev-parse --verify --quiet "$rev^{commit}") ||
        die "$path: unknown revision '$rev' (run 'just fetch' first)"
    git -C "$path" checkout --detach "$new"
    printf '%s: %s -> %s\n' "$path" "$old" "$new"
}

pin_parsing_mata() {
    local rev=$1 commit old old_nft
    commit=$(git -C subjects/mata rev-parse --verify --quiet "$rev^{commit}") ||
        die "subjects/mata: unknown revision '$rev' (run 'just fetch' first)"
    old=$(sed -n 's/^parsing_mata_rev=//p' scripts/build_version.sh)
    old_nft=$(sed -n 's/^nft_parsing_mata_rev=//p' scripts/build_version.sh)
    sed -i \
        -e "s/^parsing_mata_rev=.*/parsing_mata_rev=$rev/" \
        -e "s/^nft_parsing_mata_rev=.*/nft_parsing_mata_rev=$rev/" \
        scripts/build_version.sh
    printf 'parsing_mata_rev: %s -> %s\nnft_parsing_mata_rev: %s -> %s\nresolved: %s\n' \
        "$old" "$rev" "$old_nft" "$rev" "$commit"
}

case ${1:-} in
    fetch)
        [ $# -eq 1 ] || die 'fetch takes no arguments'
        fetch_all
        ;;
    status)
        [ $# -eq 1 ] || die 'status takes no arguments'
        status_all
        ;;
    bump-submodule)
        [ $# -eq 3 ] || die 'usage: bump-submodule <path> <rev>'
        bump_submodule "$2" "$3"
        ;;
    pin-parsing-mata)
        [ $# -eq 2 ] || die 'usage: pin-parsing-mata <rev>'
        pin_parsing_mata "$2"
        ;;
    *)
        die 'usage: update_repos.sh fetch|status|bump-submodule <path> <rev>|pin-parsing-mata <rev>'
        ;;
esac
