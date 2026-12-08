#!/usr/bin/env bash

# Prints the .emp program a Mata Script program translates to, for the tools
# whose interpreters read .emp only (brics, automatalib, automata-net): the
# translator of the harness' pyinterpret (pyinterpret/to_emp.py) accepts the
# straight-line part of the portable subset and fails on anything else.
#
#   scripts/matasc_to_emp.sh <python> <program.matasc>

set -euo pipefail
[ $# -eq 2 ] || {
    echo "usage: $0 <python> <program.matasc>" >&2
    exit 2
}
rootdir=$(cd "$(dirname "$0")/.." && pwd)
PYTHONPATH="$rootdir/harnesses/automata-program-parser/src/python" exec "$1" -m pyinterpret.to_emp "$2"
