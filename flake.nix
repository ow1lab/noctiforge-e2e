{
  description = "Exact-commit NoctiForge SDK-to-HTTP qualification";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/1e69be93f90631933f1b6cb823bc985c152d2575";

  outputs =
    { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      testPython = pkgs.python3.withPackages (ps: [ ps.pyyaml ]);
      tools = with pkgs; [
        bash
        coreutils
        curl
        devenv
        docker-client
        skopeo
        git
        grpcurl
        nix
        python3
      ];
      runner = pkgs.writeShellApplication {
        name = "noctiforge-e2e";
        runtimeInputs = tools;
        text = ''
          export PATH="${pkgs.lib.makeBinPath tools}"
          export SSL_CERT_FILE="${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
          export NIX_SSL_CERT_FILE="$SSL_CERT_FILE"
          export GIT_SSL_CAINFO="$SSL_CERT_FILE"
          export NIX_CONFIG="''${NIX_CONFIG:-}"$'\n'"extra-experimental-features = nix-command flakes"
          export NOCTIFORGE_E2E_IDENTITY=${pkgs.lib.escapeShellArg (builtins.toJSON {
            revision = self.rev or self.dirtyRev or null;
            source_nar_hash = self.narHash;
          })}
          exec python3 ${./qualify.py} "$@"
        '';
      };
    in
    {
      packages.${system}.default = runner;
      apps.${system}.default = {
        type = "app";
        program = "${runner}/bin/noctiforge-e2e";
        meta.description = "Qualify a real SDK invocation using exact SDK/Core/HTTP commits";
      };
      checks.${system}.runner-contract =
        pkgs.runCommand "qualification-runner-contract"
          {
            nativeBuildInputs = [ testPython ];
          }
          ''
            cp -r ${self} source
            chmod -R u+w source
            cd source
            python3 -m unittest discover -s tests -v
            touch "$out"
          '';
      devShells.${system}.default = pkgs.mkShell { packages = [ testPython ] ++ tools; };
    };
}
