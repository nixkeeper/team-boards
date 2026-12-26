# nixkeeper team boards

Keeps nixpkgs teams' GitHub project boards in step with their
[nixkeeper](https://github.com/nixkeeper/nixkeeper) lists. For now, the
Gaming team: its [board](https://github.com/orgs/NixOS/projects/124) and
its list, [`package-lists/gaming.nix`](https://github.com/nixkeeper/nixkeeper/blob/main/package-lists/gaming.nix).

## What it does

- **Keeps the board in step** (hourly,
  [`board.yml`](.github/workflows/board.yml)):
  - **adds the team's open PRs.** A nixpkgs PR is the team's when its title
    names a package on the list (`foo: 1.0 -> 1.1`, `foo, bar: fix build`),
    or when every package it touches is on the list (`nixos/fex: init
    module`). A treewide PR that touches a few of them as well isn't. A new
    PR goes to the column its reviews say (below), or else 🚧 Drafts,
    r-ryantm (the update bot's) or 📋 Backlog;
  - **adds the team's open issues** to Issues: those whose title names a
    package on the list (`foo: crashes on start`, `Build failure: foo`,
    `Update request: foo 1.0 → 1.1`);
  - **adds what has the team's label** too, whatever it names: any open PR
    or issue labelled `6.topic: games`, which people add by hand (new
    games' init PRs, before they're on the list);
  - **puts old ones in 📜 Legacy Backlog:** a PR or issue with no comment,
    review or commit for a year goes there instead when it's added;
  - **moves reviewed PRs on:** 👀 In review once someone other than its
    author reviews it, 👍 Approvals once nixpkgs labels its approvals
    (`12.approvals: 1`), ☑️ Approved by maintainer once a package maintainer
    approves it (`12.approved-by: package-maintainer`). Forward only, and
    only when that came after the item was last changed, so moving one back
    by hand sticks. Nothing is moved out of ✅ Done, Issues or 📜 Legacy
    Backlog;
  - **once only:** a PR or issue already on the board (archived included)
    or ever taken off it isn't added again, so taking one off keeps it off.
    At most 50 are added a run.

  The open PRs and issues come from
  [nixkeeper-prs' digest](https://github.com/nixkeeper/digest-prs), updated
  every hour.
- **Proposes the board's new packages for the list** (daily,
  [`add-inits.yml`](.github/workflows/add-inits.yml)). Merged PRs in the
  board's Done column titled `foo: init at 1.0` (or
  `foo{,-server}: init at 1.0`) add a package, and so does any package in
  nixpkgs' `pkgs/by-name` whose desktop entry is in the team's category
  (`Game`), however it got there. Once the nixpkgs nixkeeper's
  `flake.lock` pins has it (nixkeeper's CI checks the lists against that),
  it's proposed in one PR to nixkeeper, opened from the account's fork (or
  a branch of nixkeeper) and updated as more arrive. A person merges it.
  Closing it unmerged leaves its packages out for good; `ignored` in
  [`team_boards/config.py`](team_boards/config.py) does the same for any
  package. When the newest nixos-unstable has a package the pinned one
  doesn't yet, the PR updates nixpkgs in `flake.lock` too, unless that
  nixos-unstable drops a listed package (nixkeeper's weekly update deals
  with those).
- **Keeps a checklist of candidates** (in the same daily run): one issue in
  this repository, "Gaming list: candidates", with the packages that look
  like the team's but aren't on its list: named in a merged nixpkgs PR
  labelled `6.topic: games`, with a description about games (`game`,
  `emulator`, `roguelike`...), in the Games category of
  [nixsoftware.org](https://nixsoftware.org), whose categories come from
  the AppStream data packages install, or among the open-source remakes and
  clones of [osgameclones.com](https://osgameclones.com)
  ([data](https://github.com/opengaming/osgameclones), CC BY 4.0), found by
  their repository or site. Each has two tick boxes, the second below the
  first:
  - **the package's own box** adds it: it goes in the next proposal PR,
    until that's merged;
  - **"not for the list"** leaves it out for good.

  A source that can't be read is left out for the day: the run goes on
  with the others, the issue says which one, and the packages already there
  stay.

  Decided packages leave the checklist (what was decided stays in the
  issue, hidden), and new ones join it. Ticking needs write access to this
  repository.

Run by hand, it only says what it would change: `--apply` makes the
changes, as the workflows do.

```sh
BOARD_TOKEN=... nix run . -- board
BOARD_TOKEN=... nix run . -- add-inits
```

On its first run, `board --backfill` moves the PRs already on the board
whatever the time of their reviews (the workflow's "backfill" input).
`board --relegate` moves the cards this account added, and nobody changed
since, to 📜 Legacy Backlog when they've had no activity for a year (the
"relegate" input): once, for the cards added before that rule.

## Setup

Both jobs act as one GitHub account, with its classic token (the `project`
and `public_repo` scopes) in this repository's `BOARD_TOKEN` secret. The
account needs write access to the board, which GitHub gives only to a
member of the board's organization or an outside collaborator on one of its
repositories. For now it's nixkeeper's maintainer's token; a bot account can take over
by swapping the secret.

The proposals go to a branch of the account's fork of `nixkeeper/nixkeeper`
when it has one, and to a branch of `nixkeeper/nixkeeper` itself otherwise.

Another team: a line in `TEAMS` ([`team_boards/config.py`](team_boards/config.py))
with its list and board, and the token's account given write access to its board.

## AI & automation disclosure

This repository's code and documentation are written with the assistance of
an AI (Claude, by Anthropic), with a person in the loop: nixkeeper's
maintainer decides what to build, and reviews and tests every change before
it's merged. The jobs themselves are automation, for the team: they
add nixpkgs PRs and issues to the team's board and move them between its
columns (GitHub shows each addition on the PR or issue, as the token's account's), and
open PRs in nixkeeper. They never comment on, review,
label, close or merge anything in nixpkgs.

## License

MIT
