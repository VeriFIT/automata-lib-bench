# foma: the harness' NFT interpreter (interpreter/nft_interpreter.h) on foma's
# transducers (struct fsm of libfoma), reading '.mata' inputs with libmata at
# $nft_parsing_mata_rev. foma has no release tags past 0.10.0 (2021); a
# revision is a commit of https://github.com/mhulden/foma, e.g.
# 80b8d6574fe95626b5e33f2227df042dc32b2390. Its option '--minimal=yes' keeps
# foma's default of minimizing (see interpreter_foma.cc).
#
# Only the static libfoma is built: foma's CLI, which needs readline, is not.

subject="tarball:https://github.com/mhulden/foma/archive/{rev}.tar.gz"
runs="emp matasc"

build() {
    local build="$outdir/foma-build" prefix="$outdir/prefix"
    local harness_build="$outdir/harness-build" mata_prefix

    # foma's CMake searches readline.h unless READLINE_INCLUDE_DIRS is set, and
    # fails when it finds no getopt.h (outside CMake's search path in the dev
    # shell, which has it only in the compiler's); only its CLI targets use them.
    rm -rf "$build" "$prefix"
    cmake -B "$build" -S "$worktree/foma" \
        -DCMAKE_BUILD_TYPE="$build_mode" \
        -DFOMA_BUILD_SHARED:BOOL=OFF \
        -DREADLINE_INCLUDE_DIRS="$worktree/foma" \
        -DGETOPT_INCLUDE="$worktree/foma"
    cmake --build "$build" --parallel "$jobs" --target foma-static
    # 'cmake --install' would build the CLI too.
    mkdir -p "$prefix/lib" "$prefix/include"
    cp "$build/libfoma.a" "$prefix/lib/"
    cp "$worktree/foma/fomalib.h" "$worktree/foma/fomalibconf.h" "$prefix/include/"

    mata_prefix=$(libmata_prefix "$nft_parsing_mata_rev")

    echo "======== Building the C++ interpreter ========"
    cmake -B "$harness_build" -S "$harness" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_PREFIX_PATH="$prefix;$mata_prefix" \
        -DMATA_INTERPRETERS:BOOL=OFF \
        -DFOMA_INTERPRETER:BOOL=ON
    cmake --build "$harness_build" --parallel "$jobs" --target foma-nft-emp-interpreter
    cp "$harness_build/src/cpp/foma-nft-emp-interpreter" "$binary"
}
