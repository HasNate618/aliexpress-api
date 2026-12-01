{
  description = "JSON-first AliExpress search and product CLI for AI agents";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAllSystems (
        pkgs:
        let
          ae = pkgs.python3Packages.buildPythonApplication {
            pname = "aliexpress-api";
            version = "0.1.0";
            pyproject = true;
            src = ./.;

            build-system = [ pkgs.python3Packages.hatchling ];

            dependencies = with pkgs.python3Packages; [
              curl-cffi
              # nixpkgs marks patchright broken; the CLI falls back to
              # playwright, whose API it uses identically.
              playwright
            ];

            # pyproject asks for patchright; this build ships playwright instead,
            # so drop the metadata requirement rather than fail the runtime check.
            pythonRemoveDeps = [ "patchright" ];

            nativeCheckInputs = [ pkgs.python3Packages.pytestCheckHook ];
            pytestFlags = [ "-q" ];

            pythonImportsCheck = [ "aliexpress_api" ];

            # Product detail drives a real browser; put one on PATH so the CLI
            # finds it without configuration.
            makeWrapperArgs = [
              "--prefix"
              "PATH"
              ":"
              (pkgs.lib.makeBinPath [ pkgs.chromium ])
            ];

            meta = {
              description = "JSON-first AliExpress search and product CLI for AI agents";
              license = pkgs.lib.licenses.mit;
              mainProgram = "ae";
              platforms = pkgs.lib.platforms.unix;
            };
          };
        in
        {
          inherit ae;
          default = ae;
        }
      );

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/ae";
          meta.description = "Search AliExpress and read product records as JSON";
        };
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.python3
            pkgs.uv
            pkgs.chromium
            pkgs.jq
          ];
          shellHook = ''
            echo "ae dev shell: uv sync && .venv/bin/ae search \"usb-c hub\" --limit 3 --json"
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt-rfc-style);
    };
}
