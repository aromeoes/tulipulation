{
    description = "Tulipulation: a DimOS Desktop app for robot-arm manipulation";
    inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.05";
    outputs = { self, nixpkgs }:
        let
            systems = [ "aarch64-darwin" "x86_64-darwin" "x86_64-linux" "aarch64-linux" ];
            forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
        in {
            packages = forAll (pkgs: {
                # bin/dimos-app-server: the page (frontend/) and the app's API, one Python process, standard library only
                dimosApp = pkgs.runCommand "tulipulation" { } ''
                    mkdir -p $out/bin $out/share/tulipulation
                    cp -r ${self}/server ${self}/frontend $out/share/tulipulation/
                    cat > $out/bin/dimos-app-server <<EOF
                    #!${pkgs.bash}/bin/bash
                    export TULIP_FRONTEND=$out/share/tulipulation/frontend
                    exec ${pkgs.python3}/bin/python3 -I $out/share/tulipulation/server/main.py
                    EOF
                    chmod +x $out/bin/dimos-app-server
                '';
            });
        };
}
