# Replication package: How Python projects pin their pre-commit hooks

Data and scripts for the study of `.pre-commit-config.yaml` files in the 5,000 most downloaded PyPI projects
(snapshot of 19 November 2026).

## Contents
- `data/` - the frame and everything derived from it:
  `top_dump.json` (top-pypi-packages listing used), `pypi_repos.json` (project -> GitHub repository),
  `heads.json` (repository -> commit read), `files_index.json` (path -> HTTP status at that commit),
  `parsed.json` (every configuration entry), `hook_tags.json` (tags of every hook repository),
  `hook_redirects.json` and `former_owners.json` (renamed hook repositories), `tool_releases.json` and
  `mirrors.json` (PyPI release dates of hooks that mirror a PyPI project).
- `research/hook_categories.csv` - the hand-made category of every hook repository used by 3 or more
  configurations.
- `research/rq6_hand.json` - the hand classification, with a note, of every frozen pair whose tag no longer
  leads to its hash and that no mechanical rule explains.
- `data/hook_tags_history.json`, `data/hook_tags_raw.json` - the tags of the hook repositories named in frozen
  pairs, peeled and unpeeled, read on 1 December 2026.
- `results/` - `numbers.json` (every number in the paper), `entries.csv` (one row per pinned entry),
  `rq1_hook_repositories.csv`, `rq4_drift.csv`, and the integrity-check logs; for the history,
  `history.json` and `rq6.json` (every RQ5 and RQ6 number), `rq5_changes.csv` (one row per pin change, with the
  author class but not the author's name), `rq5_repos.csv`, `rq6_frozen.csv` and `rq6_classified.csv`.
- `scripts/` - collection (`01`), parsing and tag resolution (`02`), analysis (`03`), integrity check (`04`),
  tables (`06`), history collection (`11`), RQ5 and RQ6 analysis (`12`), RQ6 classification (`13`).
  The history files that `11` writes hold other projects' configuration texts and commit authors' names and
  addresses, so they are not included; `11` rebuilds them from the public repositories.

## Reproducing
Python 3.11+ with `pyyaml` and `packaging`, and `git` on the path. The configuration files themselves belong to
the projects that publish them and are not redistributed. `python scripts/01_collect.py` re-fetches each of them
from the commit recorded in `data/heads.json` (existing entries are reused, so nothing is re-resolved), then run
`02`, `03` and `04`; for the history, `11`, `12` and `13`. All network access is unauthenticated.

## Licence
Data and documentation: CC BY 4.0. Code: MIT.
