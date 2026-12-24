# Notes for working on this repository

- This makes our offline build of BentoPDF (README.md says how it fits together). It isn't a fork: BentoPDF's code stays
  out of this repository, except in `patches/`. The plan and what's decided are in togetherings-org/plans#66. Keep that
  issue up to date as work here starts and finishes.
- **Nothing may load from the internet.** What BentoPDF loads goes in `extras.json`, with a checksum, and
  `nginx/bentopdf.conf` has browsers refuse other addresses. If `tests/check_build.py` finds a new address, find out what
  it's for before adding it to the ones it knows.
- **Keep patches few and small,** each for one reason, with the reason in its message. Prefer BentoPDF's own settings
  (its `.env.example`, `vite.config.ts`, and `disabledTools`). To change a patch: in `work/bentopdf-<version>`, check out
  the commit in `bentopdf.json`, `git am ../../patches/*.patch`, change it, then
  `git format-patch --zero-commit --no-stat -N -o ../../patches <commit>`.
- **One build for each way of using it,** in `builds/`. The box's build is for plain HTTP. A computer download (later)
  runs on the computer at a secure address, so it can keep tools that the box can't. No Android app of our own:
  existing apps work better (plans#66).
- **Turn off a tool only if it can't work,** and say why in the README.
- BentoPDF's npm packages are installed from its lock file with `npm ci --ignore-scripts`. Keep it that way.
- It must stay clear that this isn't the official app: in the footer, on the source page, and in the README. AGPL-3.0 asks
  us to offer the source to everyone who uses it, so every build carries it.
- Tests: README.md, "Testing". Add a browser test for anything a patch fixes.
- Words people see: plain words, sentence case, active voice, and the Oxford comma in English lists. BentoPDF's own words
  stay as they are. Never add or take out a language without asking the owner.
- **This project's `status` issue has only its version, what's next, and what's done**, in under 2,000 characters.
  Anything still to do gets its own issue, and reference goes in `docs/` (togetherings-org/plans' README, "Current
  progress").
- **New issues** get the labels in togetherings-org/plans' README: `planned` or `idea`, `from-owner` or `from-claude`,
  and a kind when one fits (`bug`, `accessibility`, `translation`, `documentation`, `help wanted`).
- **Test pictures never go in the repository** (`screenshots/`, `kolibri-screenshots/`,
  `games-page-screenshots/`).
- Every change: add to the CHANGELOG. The version (`VERSION`) changes only in the first pull request after a release is
  published. Later pull requests add to that version's section (a plain `## X.Y.Z` heading).
- Changes reach `main` through pull requests whose **Checks passed** job is green. The owner merges, and publishes releases
  (tag `vX.Y.Z`). The Release workflow then attaches the files. Never push to `main`.
