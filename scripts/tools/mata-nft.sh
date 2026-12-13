# mata-nft: the harness' NFT interpreter (interpreter/nft_interpreter.h) linked
# against libmata of the revision, on mata's NFTs read from the '.mata' files
# as they are. Its option '--jump=repeat-symbol|no-jump' picks the
# mata::nft::JumpMode of every operation (mata's default, or z3-noodler's);
# '--intervals=yes' runs the operations on interval NFTs (mata::nftintv).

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
    cmake --build "$harness_build" --parallel "$jobs" --target mata-nft-emp-interpreter
    cp "$harness_build/src/cpp/mata-nft-emp-interpreter" "$binary"
}
