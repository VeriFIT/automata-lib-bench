# automata-lib-bench: Pipeline for comparing finite automata libraries

This repository contains data, tools, benchmarks and scripts for comparing various libraries for handling Nondeterministic Finite Automata (NFA) and other automata types.
This repository is meant to be used for running a set of benchmarks on a set of libraries.

The available tools are listed by `just tools`; each is built per revision from
its subject repository under `subjects/`, and takes as input automata in various
formats (each library tends to use different format).
The pipeline uses `pycobench` (a python benchmarknig package) to measure the time of each library and output a report in
`csv` (delimited by `;`) which lists individual measurements, results and some other metrics (e.g., time of
mintermization or optionally time of some preprocessing) for each library.
For each library, a set of source code files delegating necessary operations for particular experiments is present.

Note, that some tools/libraries are run either as a wrapper script (to simplify
the usage in benchmarking or fine-tuning the measurement) or specific binary
program that either takes an input automaton (and processes it) or might take
an input program that specifies sequence of automata operation (and executes
them in order; e.g., load automaton `A`; load automaton `B`; create
intersection of `A` and `B`).

## Setup

This repo uses git submodules; clone (or fix up an existing clone) with:

```shell
git clone --recurse-submodules <url>
# or, in an existing clone:
git submodule update --init --recursive
```

Everything is driven through [`just`](https://github.com/casey/just) recipes
(`just --list`), so the same commands work whether or not you use Nix:

- **With Nix**: `nix develop` (or let direnv do it via `.envrc`) gives you a
  shell with the C++ toolchain, `just` and `uv` already on `PATH`. The same
  operations are also exposed directly as `nix run .#<name>` (e.g.
  `nix run .#build`, `nix run .#smoke-test`) -- these just run the matching
  `just` recipe inside the flake's own devShell.
  Builds of the tools with CMake go through `ccache`, so a revision recompiles
  only what differs from the revisions built before; `CCACHE_DISABLE=1` builds
  without it. At most `COMPILE_SLOTS` compilers started through `ccache` run at
  once, counted over all builds of the user, including those of Mata, and they
  stay off the CPUs claimed with `scripts/cpu_slots.py`. The default is seven
  eighths of the cores, and `JOBS` (compile jobs, not `--jobs`) defaults to the
  same number; `COMPILE_SLOTS=0` removes the limit. `just heavy <slots> <command>`
  makes any other command wait for that many free slots; do not use it for
  measurements.
- **Without Nix**: install [`just`](https://just.systems/man/en/packages.html)
  1.38 or newer and run `just bootstrap` once. On Debian 13 (or newer) it installs
  everything: GCC >= 14, cmake, git, Python >= 3.13 with headers, `time`, `uv`,
  Boost (vata), a JDK and maven (brics, automatalib) and, where apt has it,
  the .NET 8 SDK (automata-net; Debian needs
  [Microsoft's feed](https://learn.microsoft.com/dotnet/core/install/linux-debian)).
  Ubuntu 24.04's GCC 13, Python 3.12 and just 1.21 are too old for recent mata
  revisions and this justfile. On macOS it installs cmake, Python and `uv`
  only.

Either way:

```shell
just build         # syncs pycobench's Python env (binaries are built on demand)
just smoke-test    # the pinned mata against its parent, one instance per program kind
just suite suites/tacas-24.toml v1.32.32 devel   # the paper's experiments on two revisions
```

## Repository maintenance

Updates are deliberately split by layer so that benchmark inputs, subjects and
the harness do not all move underneath existing results at once:

```shell
just fetch                         # fetch root and submodules; move no checkout
just status-outdated               # recorded/checked-out commits and upstream drift
just bump-deps                     # update only flake.lock and pycobench's uv.lock
just bump-submodule subjects/mata v1.32.45
just pin-parsing-mata v1.32.45     # the parser used by the other tools
```

`bump-submodule` refuses to overwrite tracked local changes in the submodule.
`status-outdated` uses the configured submodule branch, or the remote's default
branch, and is only as fresh as the last `just fetch`. Changing `nfa-bench` or a
parsing mata revision can change subsequent measurements; do so deliberately
and record that change with the results.

Cleanup commands list what they would remove. Pass `--apply` to remove it:

```shell
just clean 30                      # stale build worktrees, build trees and binaries
just clean-results 90              # old directories under results/data/
just clean-tmp 30                  # old files and directories under .tmp/
just clean-all 30                  # all three listings
just clean-results 90 --apply
```

Add published or otherwise valuable run directory names to `results/keep.txt`;
result cleanup also preserves targets of symlinks elsewhere under `results/`.
Results are selected by their newest file's age. Failed builds are listed by
`just clean` regardless of age, as before.

## Experiments

An _experiment_ runs **programs** on **inputs** for **builds**:

- a program is an `.emp` program or a Mata Script program (`.matasc`),
  interpreted by every build, or a C++ program `cc-programs/<name>.cc`, compiled
  against every build (see _What is measured_ below); several programs, or several _variants_ of one (the same
  program with other arguments), are compared like builds are;
- an input is a list of instances, one per line, each column (a `.mata` file)
  becoming one argument of the program: an `inputs/*.input` file, or a list
  generated from a glob (see _Inputs_);
- a build is a tool at a revision, `[<tool>:]<rev>[=<label>][,<rev>...]`; a bare
  revision is one of `mata`. `pr/<N>` stands for GitHub pull request `N` and
  expands into `<label>-base` (the commit it branched off) and `<label>-head`
  (its tip), both fetched from the subject's remote.

Every (build, program, variant) is one pycobench _method_, named
`<tool>-<label>[.<program>][.<variant>]`, so all of them are measured on exactly
the same instances into one table. The first method is the baseline of the
report.

An experiment is given on the command line, or in a suite:

```shell
# one program, three revisions of mata
just compare emp-programs/determinize.emp inputs/bench-regexps_union.input v1.32.32 devel 073777da
# a pull request against the commit it branched off, three repetitions
just compare cc-programs/trim.cc inputs/bench-double-bool-comb-cox.input --repeat 3 pr/879
# the C++ library against the Python bindings, two revisions each
just compare emp-programs/determinize.emp inputs/bench-regexps_union.input mata:v1.32.32,devel pymata:v1.32.32,devel
# two variants of one program on one revision, on every .mata file of a directory
just compare cc-programs/minimize.cc 'benchmarks/nfa-bench/benchmarks/nfa/regexps/regexps_union/*.mata' \
    --variant brzozowski=--algorithm=brzozowski --variant hopcroft=--algorithm=hopcroft devel

# suites: all their experiments, some of them, or just what they would run
just suite suites/tacas-24.toml @tools
just suite suites/quick.toml --only trim,minimize --repeat 3 pr/879
just suite suites/quick.toml --list HEAD^ HEAD
```

`scripts/bench.py --help` lists the options: `--timeout`, `--jobs`, `--repeat`,
`--memout`, `--[no-]pin`, `--build-mode`, `--metric` (a column to report on;
repeatable), `--force` (rebuild), `--test-run` (first instance only),
`--no-report`, `--output-dir`.

### Suites

A suite (`suites/*.toml`) names experiments, the defaults they run with, and
sets of builds, and includes other suites:

```toml
include = [
  "trim.toml",                                             # all its experiments
  { path = "tacas-24.toml", only = ["armc-incl", "b-smt"] },
]

[defaults]                  # for this suite's experiments and the included ones
timeout = 30                # seconds per instance
jobs = 4                    # instances measured in parallel
repeat = 1                  # measurements per instance; the minimum is kept
memout = 8                  # GB per instance (default: none)
pin = true                  # one physical core per job
build_mode = "Release"      # or RelWithDebInfo, Debug
metrics = ["runtime"]       # the columns the report compares the methods on
family = 'nft/([^/]+)/'     # also report per family: the one group of this regex in the instance name
builds = ["v1.32.32=old", "devel=new"]

[builds]                    # named sets, used as "@tools" here or on the command line
tools = ["mata:devel", "pymata:devel", "vata:for-inclusion-testing"]

[experiment.inclusion]
description = "shown by --list"
program = "emp-programs/automata_inclusion.emp"
inputs = "inputs/bench-double-automata-inclusion.input"
builds = ["@tools"]         # this experiment's own
timeout = 120               # any default, for this experiment only

[experiment.inclusion-cox]
extends = "inclusion"       # everything of 'inclusion' but what it sets
inputs = "inputs/bench-double-bool-comb-cox.input"

[experiment.minimize]
program = "cc-programs/minimize.cc"
variants = { brzozowski = "--algorithm=brzozowski", hopcroft = "--algorithm=hopcroft" }
inputs = "inputs/bench-regexps_union.input"

[experiment.compose]
program = "emp-programs/nft-compose.emp"
# A variant some tools only take: the others run just 'default'.
variants = { default = "", noodler = { args = "--jump=no-jump", tools = ["mata-nft"] } }
inputs = "benchmarks/nfa-bench/benchmarks/nft/**/composition/pair/*.mata"

[experiment.det-vs-det-min]
programs = ["emp-programs/determinize.emp", "emp-programs/determinize-minimize.emp"]
inputs = "inputs/bench-regexps_union.input"
```

A setting is taken from, last one winning: the built-in default, the
`[defaults]` of the suite defining the experiment, those of the suites including
that one (outermost last), the experiment's own keys, and the command line.
Builds on the command line replace the builds of every experiment. So a
reusable experiment leaves its builds to `[defaults]` (or to the command line),
and a suite composing it decides which builds it runs on. Unknown keys are
errors, and `--list` prints every experiment as resolved: its inputs, settings
and methods.

| suite                  | what for                                                               |
| ---------------------- | ---------------------------------------------------------------------- |
| `tacas-24.toml`        | the experiments of the TACAS'24 paper; `@tools` compares the libraries |
| `quick.toml`           | a cross-section of the others, for checking a change                   |
| `trim.toml`            | `trim()` against copy + in-place trim                                  |
| `minimize.toml`        | variants and several programs on one revision                          |
| `reduce.toml`          | `reduce()` of NFAs, of the ranges of NFTs and of NFTs                  |
| `bdd.toml`             | mata's NFTs as automata with BDDs on transitions against BDD libraries |
| `raf_rmc.toml`         | regular abstraction frameworks, lazy against explicit                  |
| `data-structures.toml` | operations bound by mata's set and transition representations          |
| `smoke.toml`           | `just smoke-test` and CI                                               |

### Inputs

`inputs` is one entry or a list of them, each becoming one table of the run:

```toml
inputs = [
  "inputs/bench-regexps_union.input",                     # a list as it is
  "benchmarks/nfa-bench/benchmarks/nfa/regexps/ftp-95_ftp-95.mata",  # one automaton, one instance
  "benchmarks/nfa-bench/benchmarks/nfa/regexps/**/*.mata",    # one instance per file
  # one instance per '<stem>-lhs.mata', the columns filled in with its stem
  { glob = "benchmarks/nfa-bench/benchmarks/nfa/automata_inclusion/*-lhs.mata",
    columns = ["{stem}-lhs.mata", "{stem}-rhs.mata"], name = "inclusion" },
  # one instance per pair of files
  { glob = "benchmarks/nfa-bench/benchmarks/nfa/email_filter/*.mata", combine = 2 },
]
```

The stem is the match without the literal end of the pattern. A single `.mata`
file is an instance of its own (written into the run as a one-line list), which
is the shortest way to look at one automaton. A column may
itself be a glob, which pycobench expands when it runs the instance, so one
instance can take a variable number of automata (`"{stem}-*.mata"`). Matches
missing a column are skipped and counted. Generated lists are written into the
run (`inputs/<name>.input`), so the run records exactly what it measured. When
an input's first column is an `.emp` program, every instance brings its own and
the experiment names no program.

### Runs

An ad hoc experiment runs into `results/data/<name>-<timestamp>/`, a suite into
`results/data/<suite>-<timestamp>/<experiment>/`. Each holds one `.csv` per
input and, next to each, a `<csv>-report/` directory with the tables and plots
(see _Reporting_). It also keeps what the run was made from: the generated
pycobench job config, copies of the programs, the generated input lists, and
`manifest.json`, which ties every method to the tool, revision and commit it was
built from and records the settings, the hashes of the programs, inputs and
suites, the revisions of this repository and its harnesses, and the machine
(CPU, governors, compiler).

## Tools and builds

A tool is one way of running programs, defined by its own file
`scripts/tools/<tool>.sh` (format in the header of `scripts/build_version.sh`):
the subject it is built from, the program kinds it runs, and a `build()`
function producing `bin/<tool>-<label>`, run as
`<binary> <program> [options] <automaton>...`. Whatever the language of the
library, that wrapper is its whole interface to the rest of the pipeline, so a
Java or a .NET library is added exactly like a C++ one. `just tools` lists them:

| tool            | subject                          | runs            | what it is                                                                                                                |
| --------------- | -------------------------------- | --------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `mata`          | `subjects/mata`                  | emp, matasc, cc | the C++ interpreter linked against that revision's `libmata`                                                              |
| `mata-mimalloc` | `subjects/mata`                  | emp, matasc, cc | `mata` with libmata built with `-DMATA_USE_MIMALLOC=ON` (mata's default on Linux; needs a revision with the option)       |
| `mata-intv`     | `subjects/mata`                  | emp, matasc     | the C++ interpreter on that revision's interval NFAs (`mata::nfaintv`; needs v1.32.45-dev.377 or later)                   |
| `pymata`        | `subjects/mata`                  | emp, matasc     | `pyinterpret`'s `MataEngine` on that revision's Python bindings                                                           |
| `vata`          | `subjects/libvata`               | emp, matasc     | the C++ interpreter on libvata (no determinization, minimization, concatenation)                                          |
| `awali`         | `tarball:` awali releases        | emp, matasc     | the C++ interpreter on awali's dynamic library                                                                            |
| `brics`         | `subjects/mata-comparison-brics` | emp, matasc     | the Java interpreter on brics (no determinization, minimization)                                                          |
| `automatalib`   | `subjects/mata-comparison-brics` | emp, matasc     | the Java interpreter on AutomataLib (no minimization, concatenation)                                                      |
| `automata-net`  | `subjects/automata-net`          | emp, matasc     | the .NET interpreter of Automata.NET (no determinization, minimization, concatenation)                                    |
| `fado`          | `pypi:fado`                      | emp, matasc     | `pyinterpret`'s `FadoEngine` on that FAdo release                                                                         |
| `automata-py`   | `pypi:automata-lib`              | emp, matasc     | `pyinterpret`'s `AutomataLibEngine` on that automata-lib release                                                          |
| `mata-bdd`      | `subjects/mata`                  | emp, matasc     | the C++ interpreter on that revision's NFTs used as automata with BDDs on transitions (no concatenation, minimization)    |
| `cudd`          | `tarball:` CUDD releases         | emp, matasc     | the C++ interpreter on symbolic NFAs with CUDD BDDs on transitions (no concatenation, minimization)                       |
| `mona`          | `tarball:` MONA tags, commits    | emp, matasc     | the C++ interpreter on MONA's DFA library (no concatenation)                                                              |
| `mata-nft`      | `subjects/mata`                  | emp, matasc     | the transducer interpreter on that revision's NFTs (`--jump=repeat-symbol\|no-jump`)                                      |
| `openfst`       | `tarball:` OpenFst releases      | emp, matasc     | the transducer interpreter on OpenFst (`StdVectorFst`, every weight One)                                                  |
| `foma`          | `tarball:` foma commits          | emp, matasc     | the transducer interpreter on foma (`--minimal=no\|yes`)                                                                  |
| `fado-nft`      | `pypi:fado`                      | emp, matasc     | `pyinterpret`'s `FadoNftEngine` on FAdo's SFTs                                                                            |
| `mata-script`   | `subjects/mata`                  | matasc          | mata's own command line, `mata script run` (the reference interpreter of Mata Script; parameters as `--param=NAME=VALUE`) |
| `artmc`         | `tarball:` VeriFIT/artmc commits | matasc          | ARTMC (OCaml) on `matasc-programs/armc.matasc` only: word model checking as unary trees (see _Regular model checking_)    |

An operation a library lacks makes the instance fail (ERR) instead of being
skipped. The Java and .NET interpreters read explicit alphabets only, so their
wrappers mintermize bitvector inputs first (`scripts/massage_arguments.py`,
cached under `build/minterm/`). The dev shell provides their toolchains (JDK,
Maven, .NET SDK, Boost for libvata); the wrappers embed the store paths, so keep
the shell rooted (e.g. with nix-direnv) to keep them from being collected.
`mata-bdd`, `cudd` and `mona` read bitvector inputs (`@NFA-bits`) only, keeping
every transition's formula (see _Automata with BDDs on transitions_).

Every library runs on the allocator it uses by default. mata is built with
mimalloc, its default (`MATA_USE_MIMALLOC`), and its C++ interpreters and
programs link mata's CMake package, which brings mimalloc along with the static
`libmata`. The other C and C++ libraries keep glibc's malloc, also those whose
interpreters read their inputs with `libmata`.

A subject is a git repository (`subjects/<name>`, revisions are tags, branches
and commits), `pypi:<package>` (revisions are versions), or `tarball:<url>`
(revisions are versions put into the URL). Each revision of a git subject is
checked out once into its own worktree under
`build/versions/<subject>/<label>/src`, and every tool builds from there into
its own directory, so revisions and tools never clobber each other and nothing
is installed system-wide. The other libraries read their `.mata` inputs with
a pinned mata (`parsing_mata_rev` in `scripts/build_version.sh`), which is not
what they are compared on.

A build is reused while its label still resolves to the commit it was built
from and the harness (interpreters and timing code), the tool file and the build
mode are the same; a label that moved (`devel`, `HEAD`, a force-pushed pull
request) is rebuilt. `just clean [days]` lists the builds not rebuilt for `days`
days (default 30) together with their worktrees and binaries, and failed builds
regardless of age; add `--apply` to remove them.

`harnesses/pycobench` is itself an independent project (its own git
repository, `pyproject.toml`/`uv.lock`, and `flake.nix`) and can be built and
run on its own -- see `harnesses/pycobench/README.md`.

### Comparing an approach or algorithm

- Implement the new approach on a branch or pull request of mata and compare
  `pr/<N>` (or `<old>=before <new>=after`): base and head are built alike and
  measured on the same instances in the same run, interleaved. A branch not
  pushed anywhere yet is fetched from the clone it lives in with
  `--fetch-from <clone>` (e.g. `--fetch-from ../mata devel my-branch=new`):
  the branches of the clone resolve first, then its remote-tracking branches
  (`origin/devel` is the clone's, as fresh as its last fetch, not the
  subject's), then the subject's own revisions.
- Operations the interpreter knows: an `.emp` program. Anything else, or a new
  API: a C++ program, built against both revisions -- it may use API only the
  new revision has behind its own variant, or be a different file per
  approach (`programs = [...]`).
- Two approaches within one revision (an algorithm parameter, a flag): variants.
- Time only the operation (`bench::measure`), not the parsing; check that the
  approaches agree (`result:` is cross-checked by the report; a C++ program
  can also fail when they disagree, like `trim.cc`).
- Operations under a millisecond: `bench::measure_repeated`, not `--repeat`.
- Use `--repeat 3` or more for the final numbers, keep the default pinning, and
  start with `--test-run` / `--list` to see that the right thing is measured.
- Put the experiment into a suite once it is worth rerunning: `quick.toml`-like
  compositions are then one command for every future change.

### Measurement noise

By default every pycobench worker is pinned to a physical core of its own,
never the core of CPU 0, so `--jobs` may not exceed the cores left; `--no-pin`
lets the workers float. `--repeat <n>` measures every instance `n` times and
keeps each cell's minimum (a cell that failed in any repeat stays failed); the
per-repeat tables are kept in `<csv>-repeats/`. `--memout <GB>` caps the
memory of every run, which is what fills the _memouts_ column of the report.

Several measurements can share the machine when each runs on CPUs of its own.
`scripts/cpu_slots.py --cpus <n> [--memory <GB>] -- <command>` waits until the
memory is available, claims `n` CPUs (a lock file per CPU in
`/tmp/alb-cpu-slots`, held while the command runs) and runs the command pinned
to them once they are idle; `bench.py` then pins its workers within those CPUs
only. Builds in Mata's development shells stay off claimed CPUs, and CPUs that
other processes keep busy are given back. CPU 0 is never claimed. The machine so
fills up with concurrent runs without two of them sharing a CPU:

```shell
scripts/cpu_slots.py --cpus 4 --memory 16 -- scripts/bench.py suites/nft-libs.toml --jobs 4
```

Builds started by such a run use only its CPUs, so build before claiming many
slots for a long time, or claim more CPUs than `--jobs`.

### Is a change faster?

`just ab <base> <candidate>` answers this with one verdict per experiment:
_faster_, _slower_, _no change_ (within `--threshold`, 2% by default) or
_unclear_. It builds the base twice, and the second build is the control: it shows
what the measurement makes of no change. All three run on every instance in
rounds with rotating order, on claimed CPUs, until the 99% confidence intervals
of the total time and of the geometric mean are clear, or `--rounds` is reached.
Different answers, and instances that only the base finishes, are reported
before any time.

```shell
just ab devel my-branch --fetch-from ~/projects/mata
just ab HEAD^ HEAD suites/nft.toml --only nft-compose
scripts/ab.py report results/data/ab-2026-12-26-01-00-00 # compare a run again
```

To resume after an interruption, repeat the same command with `--resume`.
Use an explicit `--output-dir` to name the run on both calls:

```shell
just ab HEAD^ HEAD suites/nft.toml --only nft-compose --output-dir compose-ab
just ab HEAD^ HEAD suites/nft.toml --only nft-compose --output-dir compose-ab --resume
```

Resume requires the same resolved Git commits, settings, suites (including
includes), programs and expanded input files. Keep those files unchanged while
measuring. Older runs without provenance cannot be resumed, but can still be
reported. A resumed run keeps the completed rounds and restarts the
interrupted round, saving its partial results and log under `interrupted/`.
A finished run is reported without building again or claiming CPUs.

Exit status `0` means not slower; `1` means slower, different answers or lost
instances; `2` means an execution error; `3` means the measurement completed but
was inconclusive (for example, because of noise or times below the floor).

## What is measured: programs

An experiment's program is run on every instance (line) of its inputs, each
column (a `.mata` automaton) becoming one argument, after the variant's
arguments. A program is either an `.emp` or a Mata Script program, run by every
tool's interpreter, or a C++ program, built against the libmata of every
compared revision. All print what they measure as `<name>: <value>` lines, each
becoming a column of the result table next to `runtime`, the wall-clock time of
the whole process. An operation that computes an answer also prints
`result: <answer>` (`true`/`false` for `is_empty` and `incl`), which the
report cross-checks between the compared builds, whatever their tool. Every
interpreter names an operation's time alike (`construction`, `intersection`,
`uni`, `compl`, `concat`, `determinize`, `minimize`, `trim`, `emptiness_check`,
`inclusion_check`), so a column compares it across tools, and prints the time
of every operation of the program, all its steps, as `operation`, whose sum
is the time of the program without the loading of its automata.

### `.emp` programs

For operations the interpreters already know, and for comparing libraries: a
program in `emp-programs/` is a sequence of statements, one per line, with `#`
starting a comment:

```
<var> = <op> <arg>...    # binds the result of the operation
<op> <arg>...            # discards it
load_automaton <var>     # binds the next automaton of the input line
```

An `<arg>` is either an automaton bound earlier or, for the operations that
take them, a literal the operation interprets itself. `words_of_lengths aut1 10`
for instance asks `mata::applications::strings::get_words_of_lengths()` for an
accepted word of length 10 -- the automaton is read as a one-tape transducer, so
it takes exactly one length, an n-tape NFT would take n of them.

Every operation prints its time under its own name (`words_of_lengths: 0.00026`).
A new operation is added by naming it in `STR_OP` in
`harnesses/automata-program-parser/src/cpp/interpreter/parser.h`, dispatching it
in `interpreter/interpreter.h`, and implementing it per tool (e.g. in
`interpreter_mata.cc`).

### Mata Script programs

A program in `matasc-programs/` is written in Mata Script, mata's own language
(`docs/src/script-language.md` of mata): mata runs it with its command line
(the tool `mata-script`, `mata script run`), every other tool through its
interpreter, which implements the language's portable core (`:profile core`):
the declarations, `define`, `let`, `->`, `time`, `check`, `assert`, `echo`, the
core functions, `list:reduce`/`nth`/`take`/`drop`/`length`, and the NFA and
NFT operations of the core whose counterparts the library has. A script asking
for anything else fails before any automaton is loaded. The C++ and Python
interpreters of the harness read the scripts themselves; the Java and .NET ones
(brics, automatalib, automata-net) read the `.emp` program a script translates
to (`scripts/matasc_to_emp.sh`), which the straight-line scripts of the
benchmarks have.

A script prints only what it asks for, so the benchmark scripts follow one
convention to fill the columns the `.emp` runs fill: the operation is timed as
`operation`, and the emptiness of its result checked as `result`:

```scheme
(mata-script "0.1.0" :profile core :requires (transducers))
(set-option :time-repeat "auto")   ; operations of microseconds: repeated, as bench::measure_auto
(declare-input lhs Nft)
(declare-input rhs Nft)
(define result (time "operation" (nft:compose lhs rhs)))
(check "result" (nft:language-empty? result))
(echo (concat "states: " (to-string (nft:number-of-states result))))
```

Unlike in an `.emp` run, `operation` leaves out the final emptiness or inclusion
check, unless the script times it too. Script parameters (`declare-param`) are
given by a variant as `--param=NAME=VALUE`; options of an interpreter
(`--jump=no-jump` of `mata-nft`, `--minimal=yes` of `foma`) stay variants of
that tool. `suites/tacas-24-matasc.toml` and `suites/nft-libs-matasc.toml` run
the experiments of `tacas-24.toml` and `nft-libs.toml` with the scripts, also on
`mata-script`. A suite includes another with `only = []` to extend its
experiments without running them.

### C++ programs

For anything else -- a new algorithm, a variant chosen by a parameter, an API
the interpreter does not expose, an operation of microseconds: a file
`cc-programs/<name>.cc` is a complete program, built per revision on demand
(by tools running `cc`: `mata`). It loads its arguments and measures with the
harness' `utils/mata_load.hh` and `utils/bench.hh`, which the interpreter uses
as well:

```cpp
#include <mata/nfa/nfa.hh>

#include "utils/bench.hh"
#include "utils/mata_load.hh"

int main(int argc, char **argv) {
  // Times 'mataparsing' (and 'mataminterm' for bitvector alphabets).
  const std::vector<mata::nfa::Nfa> auts{bench::load_nfas(argc, argv)};
  const mata::nfa::Nfa det{bench::measure("determinize", [&] {
    return mata::nfa::determinize(auts[0]);
  })};
  bench::report("states", det.num_of_states());
}
```

- `bench::measure(name, f)` runs `f` once, prints its time and returns its
  result. For operations of a millisecond or more; repeating them is
  `--repeat`'s job, in fresh processes.
- `bench::measure_repeated(name, f)` prints the median over batches of at least
  10 ms of the time per call, for operations too short to time once. `f` must
  not modify its inputs: copy them inside `f`.
- `bench::report(name, value)` prints anything that is not a time.
- `bench::Args` (`utils/args.hh`) reads the variant's leading
  `--<key>=<value>` options before the automata, and fails on options the
  program does not ask for, so a misspelt variant does not silently run the
  default.

Times are seconds of a monotonic wall clock, as in pyinterpret. A name may be
printed several times per run, and the column holds the sum. Names are
`[A-Za-z0-9_.-]+`, as they become columns and file names of the report.
`cc-programs/trim.cc` (out-of-place `trim()` against copy + in-place `trim()`,
on the inputs and on their product) and `cc-programs/minimize.cc` (an algorithm
per variant) are complete examples.

`cc-programs/data-structure-ops.cc` and `cc-programs/remaining-structure-ops.cc`
(`suites/data-structures.toml`) time the operations whose cost is mostly
mata's state sets, posts and deltas, each under its own name: intersection
emptiness, union of posts, membership of the words up to length 2, collapses
and shortest words of NFAs; chain emptiness of NFT sequences; determinization,
inclusion, evaluation and simulation of generated ranked tree automata
(`--kind=ta --seed=N`, the seed picking the operation); literal replacement
(`--kind=replace` with the rule and the input word as options),
noodlification, epsilon removal, NFT products and interval NFAs (`--kind=`).
Automata without a word up to length 2 get no `membership` time, as the loop
would call no library code. `inputs/data-structure-noodles/` holds generated
segment automata, from one to four epsilons between segments.

### NFT programs

The literal `str.replace_all` construction pilot compares Mata and Pynini on
the same rules and finite ASCII alphabet. It checks each result's image against
SMT-LIB literal replacement before reporting construction time in CSV.
The cases include synthetic rules and four literal rules from SMT-LIB's
`20230403-webapp` family (source filenames in the runner). The runner alternates
library order and emits five samples per rule by default (`--repeat` to change it).
Each sample starts a fresh process for either library. Startup, imports and
application are outside the construction timer. Unsupported rules have no timing.
The crossover sweep compares patterns with a repeated prefix and a mixed
suffix at fixed alphabet size. `application_ns` sums image construction over each case's
probe words, excluding input construction and equivalence checks. Native
state and transition counts describe each library's output; a Mata edge and a
Pynini arc do not represent the same unit.

Pass `--corpus /path/to/QF_SLIA` to replace the four bundled webapp examples
with unique literal rules extracted from `20230331-transducer-plus` and
`20230403-webapp`. The first source occurrence identifies each rule in the CSV.
Extraction reports duplicates and skipped regex, nonliteral, and non-plain-ASCII
operands on stderr. The CSV includes pattern length, replacement length, and
the finite alphabet size used by both libraries.

With the native toolchain from [Setup](#setup), run the following without Nix:

```shell
prefix=$(./scripts/build_version.sh --libmata-prefix "$(git -C subjects/mata rev-parse HEAD)")
cmake -S cc-programs -B build/replace-pilot -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$prefix"
cmake --build build/replace-pilot --target nft-replace-literal
uv run --script scripts/nft-replace-literal.py build/replace-pilot/nft-replace-literal
```

`uv` installs the pinned Pynini wheel in an isolated Python 3.13 environment,
including on ordinary x86-64 Linux. No Pynini install is needed for other suites.

The separate regex pilot checks [SMT-LIB `str.replace_re_all`](https://smt-lib.org/theories-UnicodeStrings.shtml):
leftmost-shortest nonempty matches, with replacement output not rescanned. It
tests both libraries against an independent membership-based oracle on all
words of length at most five over `abx`. Native Pynini is checked but not timed:
`cdrewrite` does not enforce the required match policy for every pattern. The
timed Pynini variant removes epsilon and accepted words with a shorter accepted
prefix before invoking `cdrewrite`; the cost of that adaptation is included.
Both construction timers start from a prepared pattern acceptor and exclude
startup and application. Pynini additionally reports `adaptation_ns` (filtering)
and `rewrite_ns` (building the replacement relation and compiling `cdrewrite`).
Each row is one probe word: `application_ns` sums `--application-repeat`
(default 5) unnormalized image constructions of that word with the same built
transducer, excluding input preparation and equality checks. Dividing it by the
repeat count gives the per-application cost; construction divided by the
per-application saving gives the number of applications after which a library
with costlier construction breaks even. No saving means no break-even.

With `--lengths 1000,10000,100000` the timed words are long and periodic instead:
`match` repeats a matching word, `near-miss` repeats a proper prefix of a match
ended by a character that cannot complete it, and `no-match` repeats one
character that is in no match. Each unit is checked with the oracle on four
repetitions, and the expected output of the long word is the unit's output
repeated; both libraries check their result against it at full length. Classes a
rule cannot have (a near miss of a one-character match, no match of `.*`) are
omitted. The `probe` column then holds the class.

Use the CMake configuration above, then:

```shell
cmake --build build/replace-pilot --target nft-replace-regex
uv run --script scripts/nft-replace-regex.py build/replace-pilot/nft-replace-regex
```

Append `--corpus /path/to/QF_SLIA` to benchmark unique rules extracted from
`20230331-transducer-plus` and `20230403-webapp` instead of the synthetic rules.
The CSV records the first source occurrence (`file:line:offset`), occurrence
count, and whether the pattern is nullable. Common regex operators (literal,
union, concatenation, star, plus and `re.allchar`) are supported over printable
ASCII; unsupported operators and operands are reported and not timed. The
corpus check also includes generated matching probes for longer patterns.

`suites/nft.toml` measures mata's transducer (NFT) operations on
`benchmarks/nfa-bench/benchmarks/nft`: the operands of the compositions,
applications and projections of every family, the nested `parametric/<family>`
and `rmc/<source>` included, one file per operation, one `@NFT-explicit` section per operand
(see nfa-bench's README). The files write epsilon as `<eps>`, which mata reads
since `f4adcabd`. Six programs take one such file; their variants compute the
same result in different ways:

| Program              | Variants (`--<option>=`)                                                                                                                           | Times                                                |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| `nft-compose.cc`     | `order=left\|right`, `between=none\|trim\|reduce`, `mode=auto\|general`, `jump`, `sync=<l>,<r>`, `project-out=yes\|no`, `normalization=none\|full` | `composition`, `trim`, `reduce`                      |
| `nft-concatenate.cc` | `use-epsilon=yes\|no`                                                                                                                              | `concatenation`                                      |
| `nft-apply.cc`       | `direction=forward\|backward`, `via=apply\|compose\|word\|invert`, `jump`                                                                          | `to_nfa`, `apply`                                    |
| `nft-project.cc`     | `keep=0\|1`, `then=none\|reduce\|minimize\|remove-epsilon-reduce`, `report-input=no\|yes` (the input's `input_states`, `input_useful_states`)      | `projection`, `remove-epsilon`, `reduce`, `minimize` |
| `nft-transform.cc`   | `operation=invert\|trim\|reduce\|determinize\|remove-epsilon`                                                                                      | the operation                                        |
| `nft-inclusion.cc`   | `operation=included\|equivalent`, `against=reduce\|next`, `jump`                                                                                   | the operation                                        |

`then=remove-epsilon-reduce` reproduces Noodler's projection pipeline. `build_version.sh` passes the exact Mata source
checkout to the program build: revisions with the internal projection bisimulation reducer (VeriFIT/mata#1306) use it,
and older revisions fall back to public simulation-based `nfa::reduce()`. The `nft-noodlify-projection` experiment runs
this variant on both levels of the curated `noodlify_projection` corpus.

`jump=repeat-symbol|no-jump` is the `mata::nft::JumpMode` of the operation. With mata's default, `repeat-symbol`,
`mode=auto` composes by the general algorithm, or, since VeriFIT/mata#996, by the fast one when neither NFT has a jump,
EPSILON or DONT_CARE: the suite's `default` variant measures that call. z3-noodler composes and applies with `no-jump`,
for which `auto` takes the fast algorithm, measured by the suite's `fast` and `*-fast` variants. `sync` (default `1,0`) gives the synchronized level of
each NFT, `project-out` whether the result drops it, and `trim=yes` trims every composition (by mata's
`CompositionNormalization::Trim` where it has it), as z3-noodler does with the compositions of NFTs of more than two
levels it builds for length constraints, which the `nft-length-formula-*` experiments measure.

Each reports the `states` and `transitions` of its result and, as `result`,
whether the result is empty, which every variant must agree on and the report
cross-checks. `cc-programs/nft.hh` loads the NFTs and times every step with
`bench::measure_auto`: one run for a call of 10 ms or more, otherwise the median
of repeated batches, as `measure_repeated`, since most NFT operations on these
benchmarks take microseconds. Every step is also printed as `operation`, whose
sum is the time of the variant's whole operation; the suite reports on it
(`metrics = ["operation"]`), as the runtime of the process is mostly its start,
the parsing and the repetitions. A variant that cannot compute an instance
(`via=word` of a language of more than one word) exits with status 2, an error
of that run.

`suites/nft-membership.toml` measures `Nft::is_in_lang_by_levels()` with
`cc-programs/nft-membership.cc`. A row of its `.input` files is an NFT and one
comma-separated decimal-symbol word per level, separated by `|`. The variants
set `jump=repeat-symbol|no-jump`, `cycles=yes|no|auto` (the `has_epsilon_cycles`
argument; `yes` takes the general search, `auto` asks `has_epsilon_cycle()`),
`prefix=yes|no` and `batch=no` (one call, for instances of seconds);
`--derive=accept` measures the membership of an accepting word of the NFT
instead.

### Transducer libraries

`suites/nft-libs.toml` compares transducer libraries on the same `.emp`
programs (`emp-programs/nft-*.emp`): `compose`, `composeall` (a chain, folded
from the left), `image l t`, `preimage t l` (a language given as its identity
NFT), `domain`, `range`, `invert`, `trim`, `union`, `concat`, each followed by
`is_empty`. They run on every family of `benchmarks/nft`: the operands z3-noodler
composes and applies (replace operations, `noodlify_for_transducer()`), the
parametric families (alphabets of up to 65536 symbols, the n-th symbol from the
end, chains of `replace_all`, growing languages), and NFTs of other sources
(regular model checking, morphological analysers of OMorFi, TRmorph and
GiellaLT, Apertium dictionaries, text normalisation grammars, Kleenex
programs; see nfa-bench's README). The interpreter
(`interpreter/nft_interpreter.h` of the harness) times each operation itself,
repeated when shorter than 10 ms, as its name and as `operation`; `result`
(emptiness) is cross-checked. `states`/`transitions` are in each library's own
form, so they are not comparable: mata counts the states between the tapes.

| tool       | transducer                                 | differences in work from mata                                                                                       |
| ---------- | ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------- |
| `mata-nft` | mata's NFT, one level per tape             | variant `noodler` (`--jump=no-jump`) takes z3-noodler's fast composition and application                            |
| `openfst`  | `StdVectorFst`, arcs read a pair of labels | one start state; Compose sorts the right operand lazily and trims; image/preimage compose then project              |
| `foma`     | `struct fsm`, arcs read a pair of symbols  | compose determinizes and prunes its operands (blows up on `symbol_from_end_nondet`); `--minimal=yes` also minimizes |
| `fado-nft` | `SFT` (Python), languages as `NFA`         | image builds every pair of states up front; slow, so its experiments (`fado-*`) run on the webapp family only       |

The libraries but mata read the NFTs through the pinned libmata
(`nft_parsing_mata_rev` in `scripts/build_version.sh`), as transducers whose
transitions read a pair of symbols; NFTs of more than two tapes are rejected.
The report adds box plots and, by the suite's `family` regular expression,
summaries and box plots per benchmark family:

```shell
scripts/bench.py suites/nft-libs.toml --fetch-from ../mata                # mata, OpenFst, foma
scripts/bench.py suites/nft-libs.toml --only fado-compose-pair,fado-image  # with FAdo
```

Not covered: awali's transducers (its tarball host was unreachable),
Automata.NET's symbolic transducers (VeriFIT's fork keeps only the automata),
and the BDD-based libraries (MONA, SPOT), a separate work package.

### Automata with BDDs on transitions

`suites/bdd.toml` asks whether mata's NFTs can serve as automata whose
transitions carry BDDs: it runs the TACAS'24 experiments with bitvector inputs
(`@NFA-bits`, 6 to 16 variables) on

- `mata-bdd`: an automaton over n variables is an NFT of n levels. Its states
  are the NFT's states of level 0, and the guard of the transitions from a state
  to a state is its BDD laid out in the NFT: a node is a state of the level of
  its variable, reading 0 or 1 to its children; a child skipping variables is
  reached by a jump, read with `JumpMode::AppendDontCares` (DONT_CARE on the
  skipped levels), so the NFT is as small as the BDD. The operations are mata's
  NFT algorithms: `intersection()` and `is_included()` read the jumps and
  DONT_CAREs themselves, complementation and determinization unwind them into
  0 and 1 first (timed as `unwind`).
- `cudd`: symbolic NFAs with explicit states and one CUDD BDD per pair of
  states, with the textbook algorithms: the product conjoins the guards, the
  subset construction splits the guards of a macrostate into the regions of its
  targets, inclusion is the antichain algorithm over that construction. It is
  the baseline of the report.
- `mona`: MONA's DFA library. MONA has DFAs only, so an NFA is determinized
  while it is loaded (projecting out variables that choose among the targets,
  as MONA quantifies), which its `construction` includes and which blows up
  where the subset construction does.
- `mata`: mata's own way, mintermizing the inputs into explicit NFAs.

The three read their inputs with the harness' `utils/bits_load.hh`, not with
mata, and `mata-bdd` and `mona` lay out the guards of `utils/robdd.hh`, so
they all start from the same canonical BDDs. Compare `operation`, the
operations of the program, rather than `runtime`, which also holds the parsing
(`parsing`, `mataparsing`), the construction of the automata (`construction`,
and `mataminterm` for `mata`) and the start of the process:

```shell
scripts/bench.py suites/bdd.toml --fetch-from ../mata --repeat 3
scripts/bench.py suites/bdd.toml --only lia-symbolic mata-bdd:v1.32.45-dev.57,devel cudd:3.0.0
```

Two pre-existing mata issues can produce complement disagreements:
`mata::nft::complement` of an automaton with no initial states accepts only
the empty word instead of the full language, and the shared alphabet used for
the mintermized `mata` automata need not contain a minterm that no transition
accepts. Check `disagreements.csv` before comparing their complement answers.

### Regular model checking

`suites/armc.toml` compares abstract regular model checking (Bouajjani,
Habermehl, Vojnar, CAV 2004, [doi:10.1007/978-3-540-27813-9_29](https://doi.org/10.1007/978-3-540-27813-9_29))
in mata and in ARTMC, the OCaml prototype of abstract regular tree model
checking ([VeriFIT/artmc](https://github.com/VeriFIT/artmc); Bouajjani,
Habermehl, Rogalewicz, Vojnar, SAS 2006,
[doi:10.1007/11823230_5](https://doi.org/10.1007/11823230_5)), on the safety
problems from ARTMC, Hades, and the SAS'06 and MEMICS'07 list examples in nfa-bench:
`benchmarks/nft/rmc/<source>/model_checking/*.mata`. Each file contains three
sections: the NFA of initial configurations, the synchronous two-level NFT of
one step, and the NFA of bad configurations. The tree-derived inputs are
word models, not inputs to a tree API; see nfa-bench for the restrictions.

- `mata-script` runs `matasc-programs/armc.matasc`, mata's
  `examples/rmc/armc.matasc` with the three automata as inputs: the
  finite-length abstraction (`--param=abstraction=length`, its default) or
  predicate abstraction (`abstraction=predicates`), forwards or backwards
  (`verification-direction`), with every state of a predicate or only its
  language as a predicate (`predicate-granularity=states|languages`).
- `artmc` builds the repository's flake (`nix build`, its own OCaml 4.14 with
  camlp4) and runs its driver `artmc-run` through `scripts/mata2artmc.py`,
  which writes a word `a1 ... an` as the unary tree `an(...a1(start))` and maps
  the parameters: predicate abstraction only (ARTMC's structure-preserving
  loops), starting from the bad configurations (`predicate-seed=bad`),
  `predicate-granularity` to all states or the initial states of the
  predicates. It rejects jumps, epsilon and other non-synchronous inputs
  rather than silently changing the relation.

Both print `result` (`safe`, `unsafe`, or `unknown` when the predicate
refinement cycles), and `operation`, the verification without loading the
problem. The report flags differences in `result`; only `safe` versus
`unsafe` is a disagreement between conclusive verdicts.

`armc-dfs` runs the larger depth-first traversal model separately.
`armc-bounded-heaps` runs the finite heap graphs from the OCaml red-black
programs and the original MONA prototype. Neither gives a verdict for
arbitrary heap shapes and sizes.

```shell
scripts/bench.py suites/armc.toml --only armc --fetch-from ../mata
scripts/bench.py suites/armc.toml --only armc mata-script:devel   # mata alone, every variant
```

`suites/raf_rmc.toml` runs the safety check of regular abstraction frameworks
(Czerner, Esparza, Krasotin, Welzel-Mohr, CONCUR 2024,
[arXiv:2404.10752](https://arxiv.org/abs/2404.10752)), as in dodo, on dodo's
problems in nfa-bench with its `trap`, `siphon` and `flow` interpretations
(`benchmarks/nft/rmc/dodo/raf`). `matasc-programs/raf_rmc.matasc` runs it lazily
(`--param=engine=lazy`, mata-lazy) or with Mata's explicit operations
(`engine=explicit`). `result` is `safe` or `unknown` (not proved).

## Reporting

Every run ends with the tables and plots comparing the measured builds; they are
regenerated from a finished run with

```shell
just report results/data/<run>
just report results/data/<run> --metric words_of_lengths --timeout 10
```

For each metric (`runtime` by default, `--metric all` for every metric the
builds share) the report holds

- `summary-<metric>.{md,tex,csv}` -- per build: finished runs, timeouts,
  memouts, errors, and the mean/median/max/total of the metric, plus its PAR-2
  score when a `--timeout` is given,
- `pairwise-<metric>.{md,tex,csv}` -- per build against the baseline: instances
  only one of them finished, how often it is faster, and the
  median/min/max/total speed-up where both finished,
- `scatter-<metric>-<baseline>-vs-<build>.{pdf,png}` -- log-log scatter plot,
  with the runs that produced no measurement drawn on the border lines,
- `cactus-<metric>.{pdf,png}` -- instances finished within a time limit,
- `box-<metric>.{pdf,png}` -- the distribution of the metric per build, over
  the instances it finished,
- with the suite setting `family` (`--family <regex>` of `scripts/report.sh`):
  `summary-<metric>-by-family.{md,tex,csv}` and `box-<metric>-by-family.{pdf,png}`,
  the same per family of instances,
- `disagreements.csv` -- instances on which the builds reported different
  answers, when there are any.

The tool behind this is `harnesses/pycobench/src/pyco_plot.py`; it reads the
engines and metrics off the result table's header and knows nothing about
automata, so it reports any pycobench run.
