{
  description = "Keep nixpkgs teams' GitHub project boards in step with nixkeeper's lists.";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    treefmt-nix = {
      url = "github:numtide/treefmt-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      flake-utils,
      treefmt-nix,
    }:
    flake-utils.lib.eachDefaultSystem (
      system:
      let
        pkgs = import nixpkgs { inherit system; };
        inherit (pkgs) lib;

        # The code and its tests: the standard library only, so the workflow
        # runs it with the runner's own Python.
        src = lib.fileset.toSource {
          root = ./.;
          fileset = lib.fileset.unions [
            ./team_boards
            ./tests
          ];
        };

        # `nix fmt` formats everything; checks.formatting fails on anything
        # unformatted. ruff's settings live in pyproject.toml.
        treefmt = treefmt-nix.lib.evalModule pkgs {
          projectRootFile = "flake.nix";
          programs = {
            nixfmt.enable = true;
            ruff-format.enable = true;
            ruff-check.enable = true; # safe auto-fixes, e.g. import order
          };
        };

        linters = with pkgs; [
          ruff
          deadnix
          statix
          actionlint
          shellcheck # used by actionlint for the workflows' run: scripts
        ];
      in
      {
        formatter = treefmt.config.build.wrapper;

        # The tests' coverage, for Codecov: the same tests as checks.tests,
        # under coverage.py (its settings: pyproject.toml's [tool.coverage.*]).
        # It writes coverage.xml at the top of its output, with paths relative
        # to the checkout; CI uploads it. checks.tests decides whether the
        # tests pass.
        packages.coverage =
          pkgs.runCommand "team-boards-coverage"
            {
              nativeBuildInputs = [ (pkgs.python3.withPackages (ps: [ ps.coverage ])) ];
              src = lib.fileset.toSource {
                root = ./.;
                fileset = lib.fileset.unions [
                  ./team_boards
                  ./tests
                  ./pyproject.toml
                ];
              };
            }
            ''
              mkdir -p $out
              cd $src
              export COVERAGE_FILE=$TMPDIR/.coverage # the source is read-only
              coverage run -m unittest discover -s tests -t . -v
              coverage xml -o $out/coverage.xml
              coverage report --format=total | sed 's/^/Total coverage: /; s/$/%/'
            '';

        # `nix run . -- board` (or add-inits): says what it would change;
        # --apply makes the changes, as the workflows do. Needs BOARD_TOKEN.
        apps.default = {
          type = "app";
          program = lib.getExe (
            pkgs.writeShellScriptBin "team-boards" ''
              PYTHONPATH=${src} exec ${lib.getExe pkgs.python3} -m team_boards "$@"
            ''
          );
          meta.description = "Add PRs to the teams' boards, and propose their new packages for the lists";
        };

        checks = {
          tests =
            pkgs.runCommand "team-boards-tests"
              {
                nativeBuildInputs = [ pkgs.python3 ];
              }
              ''
                cd ${src}
                python3 -m unittest discover -s tests -t . -v
                touch $out
              '';
          formatting = treefmt.config.build.check self;
          lint = pkgs.runCommand "team-boards-lint" { nativeBuildInputs = linters; } ''
            cd ${self}
            export HOME=$TMPDIR
            ruff check --no-cache .
            deadnix --fail .
            statix check .
            # Named explicitly: on its own actionlint looks for .git, which the
            # flake source (CI's view of the repo) doesn't include.
            actionlint .github/workflows/*.yml
            touch $out
          '';
        };

        devShells.default = pkgs.mkShell {
          packages = [
            pkgs.python3
            treefmt.config.build.wrapper
          ]
          ++ linters;
        };
      }
    );
}
