# openfst: the harness' NFT interpreter (interpreter/nft_interpreter.h) on
# OpenFst's StdVectorFst, reading '.mata' inputs with the libmata pinned for
# transducers. OpenFst publishes release tarballs only; a revision is the
# version, e.g. 1.8.5.
#
# Only the static libfst is built (--disable-shared --enable-static, no
# fst::script, binaries or extensions), with OpenFst's own flags: autoconf's
# default CXXFLAGS '-g -O2' plus the '-std=c++17 -fno-exceptions' its configure
# adds, whatever the build mode.

subject="tarball:https://www.openfst.org/twiki/pub/FST/FstDownload/openfst-{rev}.tar.gz"
runs="emp matasc"

build() {
    local build="$outdir/openfst-build" prefix="$outdir/prefix"
    local harness_build="$outdir/harness-build" mata_prefix

    rm -rf "$build" "$prefix"
    mkdir -p "$build"
    # An inherited CXXFLAGS would replace OpenFst's defaults.
    (cd "$build" && env --unset=CXXFLAGS "$worktree/configure" \
        --prefix="$prefix" --disable-shared --enable-static --disable-bin \
        >/dev/null)
    make -C "$build" --jobs="$jobs" >/dev/null
    make -C "$build" install >/dev/null

    mata_prefix=$(libmata_prefix "$nft_parsing_mata_rev")

    echo "======== Building the C++ interpreter ========"
    cmake -B "$harness_build" -S "$harness" \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_PREFIX_PATH="$prefix;$mata_prefix" \
        -DMATA_INTERPRETERS:BOOL=OFF \
        -DOPENFST_INTERPRETER:BOOL=ON
    cmake --build "$harness_build" --parallel "$jobs" --target openfst-nft-emp-interpreter
    cp "$harness_build/src/cpp/openfst-nft-emp-interpreter" "$binary"
}
