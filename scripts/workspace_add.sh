#!/usr/bin/env bash

# Creates a jj workspace under '.workspaces/<name>' without copying or cloning
# the submodules into it.
#
# By default 'benchmarks/nfa-bench' and 'benchmarks/benchmarks-automatalib' are
# symlinks to the main checkout's (several GiB), which is right for running
# benchmarks. The nfa-bench revision pinned at <rev> must match the main
# checkout's, so the workspace never runs on other inputs than its commit names.
# With --edit-benchmarks, nfa-bench is instead its own checkout, as below; each
# --sparse <dir> (implies --edit-benchmarks) limits that checkout to the given
# directories of nfa-bench (git sparse-checkout, cone mode) instead of all of it.
#
# The harness submodules are git worktrees of the main checkout's clones at the
# pinned revisions: commits there leave the main checkout alone, and nothing is
# cloned again. Subjects need none, scripts/build_version.sh checks them out.
#
# Usage: scripts/workspace_add.sh [--edit-benchmarks] [--sparse <dir>]... <name> [<rev>]  (rev defaults to @-)
# Example: scripts/workspace_add.sh --sparse benchmarks/nft/rmc new-rmc master
# Removal: jj workspace forget <name>; rm -rf .workspaces/<name>; then
# 'git worktree prune' in the main checkout's harness (and nfa-bench) submodules.

set -euo pipefail

usage="usage: $0 [--edit-benchmarks] [--sparse <dir>]... <name> [<rev>]"
edit_benchmarks=false
sparse=()
while [ $# -gt 0 ]; do
    case $1 in
        --edit-benchmarks) edit_benchmarks=true ;;
        --sparse)
            [ $# -ge 2 ] || {
                echo "$usage" >&2
                exit 2
            }
            edit_benchmarks=true
            sparse+=("$2")
            shift
            ;;
        -*)
            echo "$usage" >&2
            exit 2
            ;;
        *) break ;;
    esac
    shift
done
if [ $# -lt 1 ] || [ $# -gt 2 ]; then
    echo "$usage" >&2
    exit 2
fi
name=$1
rev=${2:-@-}

root=$(jj workspace root --name default)
ws=$root/.workspaces/$name
commit=$(jj --repository "$root" log --no-graph --revisions "$rev" --template commit_id)
pinned() { git -C "$root" rev-parse "$commit:$1"; }

worktreed=(harnesses/pycobench harnesses/automata-program-parser)
if $edit_benchmarks; then
    worktreed+=(benchmarks/nfa-bench)
else
    recorded=$(pinned benchmarks/nfa-bench)
    current=$(git -C "$root/benchmarks/nfa-bench" rev-parse HEAD)
    if [ "$current" != "$recorded" ]; then
        echo "error: $rev pins nfa-bench at $recorded, the main checkout has $current;" >&2
        echo "       check out the pinned revision there or use --edit-benchmarks" >&2
        exit 1
    fi
fi

jj --repository "$root" workspace add --name "$name" --revision "$commit" "$ws"

for path in "${worktreed[@]}"; do
    rmdir "$ws/$path"
    git -C "$root/$path" worktree prune
    if [ "$path" = benchmarks/nfa-bench ] && [ ${#sparse[@]} -gt 0 ]; then
        # Without --no-checkout git would write all files before sparse-checkout trims them.
        git -C "$root/$path" worktree add --detach --no-checkout "$ws/$path" "$(pinned "$path")"
        git -C "$ws/$path" sparse-checkout set --cone -- "${sparse[@]}"
        git -C "$ws/$path" checkout --quiet
    else
        git -C "$root/$path" worktree add --detach "$ws/$path" "$(pinned "$path")"
    fi
done
if ! $edit_benchmarks; then
    rmdir "$ws/benchmarks/nfa-bench"
    ln -s "$root/benchmarks/nfa-bench" "$ws/benchmarks/nfa-bench"
fi
if [ -e "$root/benchmarks/benchmarks-automatalib" ]; then
    ln -s "$root/benchmarks/benchmarks-automatalib" "$ws/benchmarks/benchmarks-automatalib"
fi

echo "workspace: $ws"
