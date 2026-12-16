# mata-intv: the harness' C++ interpreter on mata's interval NFAs
# (mata::nfaintv), linked against libmata of the revision. Reads the same
# '.mata' inputs as mata: it loads them with the shared reader and converts
# every NFA with NfaIntv::from_nfa().

subject=subjects/mata
runs="emp matasc"

build() {
    local build="$outdir/mata-build" prefix="$outdir/prefix"
    local harness_build="$outdir/harness-build"

    cmake -B "$build" -S "$worktree" \
        -DCMAKE_BUILD_TYPE="$build_mode" \
        -DCMAKE_INSTALL_PREFIX="$prefix" \
        -DBUILD_TESTING:BOOL=OFF \
        -DMATA_BUILD_EXAMPLES:BOOL=OFF
    cmake --build "$build" --parallel "$jobs" --target libmata
    cmake --install "$build" >/dev/null

    echo "======== Building the C++ interpreter ========"
    cmake -B "$harness_build" -S "$harness" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_PREFIX_PATH="$prefix"
    cmake --build "$harness_build" --parallel "$jobs" --target mata-intv-emp-interpreter
    cp "$harness_build/src/cpp/mata-intv-emp-interpreter" "$binary"
}
