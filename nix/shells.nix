{ inputs, ... }:
{
  perSystem =
    { pkgs, lib, ... }:
    {
      devShells =
        let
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
