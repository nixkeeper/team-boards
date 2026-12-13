# nixkeeper team boards

Keeps nixpkgs teams' GitHub project boards in step with their
[nixkeeper](https://github.com/nixkeeper/nixkeeper) lists. For now, the
Gaming team: its [board](https://github.com/orgs/NixOS/projects/124) and
its list, [`package-lists/gaming.nix`](https://github.com/nixkeeper/nixkeeper/blob/main/package-lists/gaming.nix).

## What it does

- **Adds the team's open PRs to its board** (hourly,
  [`add-prs.yml`](.github/workflows/add-prs.yml)). A nixpkgs PR is the
  team's when its title names a package on the list (`foo: 1.0 -> 1.1`,
  `foo, bar: fix build`), or when every package it touches is on the list
  (`nixos/fex: init module`). A treewide PR that touches a few of them as
  well isn't. The open PRs come from
  [nixkeeper-prs' digest](https://github.com/nixkeeper/digest-prs), updated
  every hour. A PR is added once: one already on the board (archived
  included) or ever taken off it is left alone, so taking a PR off the
  board keeps it off. At most 50 are added a run.
- **Proposes the board's new packages for the list** (daily,
  [`add-inits.yml`](.github/workflows/add-inits.yml)). Merged PRs in the
  board's Done column titled `foo: init at 1.0` (or
  `foo{,-server}: init at 1.0`) add a package. Once nixos-unstable has it,
  it's proposed in one PR to nixkeeper, opened from the bot's fork and
  updated as more arrive. A person merges it. Closing it unmerged leaves
  its packages out for good; `ignored` in
  [`team_boards/config.py`](team_boards/config.py) does the same for any
  package.

Run by hand, it only says what it would change: `--apply` makes the
changes, as the workflows do.

```sh
BOARD_TOKEN=... nix run . -- add-prs
BOARD_TOKEN=... nix run . -- add-inits
```

## Setup

Both jobs act as a bot account, with its token in the `BOARD_TOKEN`
secret:

1. A GitHub account for the bot, with write access to the board (a
   project admin adds it under the board's settings, Manage access).
2. Its fork of `nixkeeper/nixkeeper`, named `nixkeeper`. The proposals come
   from there, so the bot needs no write access to nixkeeper.
3. A classic token of the bot's with the `project` and `public_repo`
   scopes, saved as this repository's `BOARD_TOKEN` secret.

Another team: a line in `TEAMS` ([`team_boards/config.py`](team_boards/config.py))
with its list and board, and the bot added to its board.

## AI & automation disclosure

This repository's code and documentation are written with the assistance of
an AI (Claude, by Anthropic), with a person in the loop: nixkeeper's
maintainer decides what to build, and reviews and tests every change before
it's merged. The jobs themselves are automation, for the team: they
add nixpkgs PRs to the team's board (which GitHub shows on each PR as the
bot adding it), and open PRs in nixkeeper. They never comment on, review,
close or merge anything in nixpkgs.

## License

MIT
