{ inputs, ... }:
{
  perSystem =
    { pkgs, lib, ... }:
    {
      devShells =
        let
          # Identifies the compiler for ccache. The compiler wrappers of Nix take
          # flags from the environment, including the include paths of
          # dependencies. ccache does not hash these on its own, and would return
          # objects built against another version of a dependency.
          ccacheCompilerCheck = pkgs.writeShellScript "ccache-compiler-check" ''
            realpath -- "$1"
            printf '%s\n' "$NIX_CFLAGS_COMPILE_BEFORE" "$NIX_CFLAGS_COMPILE" "$NIX_CXXSTDLIB_COMPILE" \
              "$NIX_HARDENING_ENABLE" "$NIX_ENFORCE_NO_NATIVE"
          '';
          # Limits how many compilers run at once over all builds of the user.
          # The script is the same as in Mata and Z3-Noodler, whose builds share
          # the slots.
          compileSlot = pkgs.writeScript "compile-slot" ''
            #!${lib.getExe pkgs.perl}
            ${builtins.readFile ./compile-slot.pl}
          '';
          devShellEnv =
            {
              compiler ? "gcc",
            }:
            pkgs.mkShell.override
              {
                # Override stdenv in order to change compiler.
                stdenv =
                  if compiler == "clang" then
                    pkgs.clangStdenv
                  else if compiler == "gcc" then
                    pkgs.gccStdenv
                  else
                    throw "Invalid compiler value";
              }
              {
                name = "mata-${compiler}-dev";

                # uv-installed wheels (numpy, used by pycobench's compare_profiles)
                # link against libz at runtime.
                LD_LIBRARY_PATH = lib.makeLibraryPath [
                  pkgs.stdenv.cc.cc
                  pkgs.zlib
                ];

                # libvata's CMake needs Boost's 'system' component, gone in 1.89
                # (scripts/tools/vata.sh).
                BOOST_ROOT = "${pkgs.boost188.dev}";

                env = {
                  # Read by CMake when it configures a build directory.
                  CMAKE_C_COMPILER_LAUNCHER = "ccache";
                  CMAKE_CXX_COMPILER_LAUNCHER = "ccache";
                  CCACHE_COMPILERCHECK = "${ccacheCompilerCheck} %compiler%";
                  # Runs only the compilations that miss the cache, so cache hits
                  # never wait for a slot.
                  CCACHE_PREFIX = "${compileSlot}";
                  # Share builds with debug information between revisions, too. It
                  # may then name the sources of the revision that compiled the
                  # object first.
                  CCACHE_NOHASHDIR = "1";
                };

                shellHook = ''
                  # Paths below the main checkout are hashed as relative, so that
                  # the revisions in 'build/versions' share the cache, also
                  # between worktrees.
                  CCACHE_BASEDIR="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
                  case "$CCACHE_BASEDIR" in
                    */.git) CCACHE_BASEDIR="''${CCACHE_BASEDIR%/.git}" ;;
                    *) CCACHE_BASEDIR="$PWD" ;;
                  esac
                  export CCACHE_BASEDIR

                  # As the slots are shared, every build may ask for all of them.
                  default_jobs=$((($(nproc) * 7 + 7) / 8))
                  export COMPILE_SLOTS="''${COMPILE_SLOTS:-$default_jobs}"
                  if [ "$COMPILE_SLOTS" != 0 ]; then default_jobs="$COMPILE_SLOTS"; fi
                  export JOBS="''${JOBS:-$default_jobs}"
                  unset default_jobs
                '';

                inputsFrom =
                  with inputs.self.packages.${pkgs.stdenv.hostPlatform.system};
                  [
                  ]
                  ++ [
                    inputs.tools-mata.devShells.${pkgs.stdenv.hostPlatform.system}.${compiler}
                  ];

                packages = with inputs.self.packages.${pkgs.stdenv.hostPlatform.system}; [
                ];

                buildInputs =
                  with pkgs;
                  [
                    ccache
                    btop
                    just
                    uv
                    # uv cannot run its own downloaded CPython on NixOS, so the
                    # per-revision venvs are created from the interpreters here.
                    # pycobench needs >= 3.14; the mata bindings build on python3.
                    python3
                    python314
                    yazi
                    helix

                    # Toolchains of the other libraries (scripts/tools/*.sh). Their
                    # wrappers embed these store paths: a GC root of the shell
                    # (e.g. nix-direnv's) keeps them from being collected.
                    jdk21_headless
                    maven
                    dotnet-sdk_8
                    # MONA's configure (scripts/tools/mona.sh) checks for them;
                    # foma (scripts/tools/foma.sh) needs them and zlib.
                    flex
                    bison
                    zlib
                    # mata's command line, which runs Mata Script (scripts/tools/mata-script.sh);
                    # its build of libmata finds mimalloc installed rather than downloading it.
                    cargo
                    rustc
                    mimalloc
                    pkg-config

                    git
                    jujutsu
                    # pycobench measures every run with GNU time.
                    time
                    # coreutils
                    # gnumake
                    # pkgs.gcc

                    # pkgs.clang

                    # Formatting and linting.
                    # clang-tools
                    # cppcheck
                    nixd
                    nixfmt
                    yamlfmt
                    taplo
                    prettier
                    prettierd
                  ]
                  ++ (
                    if pkgs.stdenv.hostPlatform.system != inputs.flake-utils.lib.system.aarch64-darwin then
                      [
                        gdb
                      ]
                    else
                      [ ]
                  );
              };
          clang = devShellEnv { compiler = "clang"; };
          gcc = devShellEnv { compiler = "gcc"; };
        in
        {
          inherit gcc clang;
          default = gcc;
        };
    };
}
