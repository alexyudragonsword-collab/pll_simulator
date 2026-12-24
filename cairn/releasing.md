# Releasing

Current truth about cutting a release, beyond the mechanics in
`CONTRIBUTING.md` ("Releasing") and `AGENTS.md`.  Written at v0.9.7, the
first release whose notes had to account for numbers that moved.

## How the "what moved" table is made

Measure it; do not assemble it from pull-request texts.  Between v0.9.6 and
v0.9.7 four changes moved stock numbers and several figures moved more than
once (`sspll_frac_19p2m_4p806g`: 287.87, 155.56, 155.60, 171.97 fs), while
the PR texts gave full figures for three presets of eleven.

1. Two `git worktree`s outside the tree, the old tag and the release commit,
   each used through `PYTHONPATH=<worktree>/src` so one environment runs both.
2. One version-agnostic script per preset: `analyze()` (each row integrated
   and read at spot offsets), `simulate()` noise on / off / fine with the
   record hashed, `compare_domains`, `corner_report`, the config walked field
   by field, `export()` hashed per file, the clock profile.
3. A lighter pass of the same on every commit that touches `src/pllsim`, to
   say which change moved which number.  That pass is also what proves the
   other changes moved nothing.
4. The old version's example scripts, unchanged, against both libraries.
   This is what found that v0.9.6's ex03 / ex04 stop locking.
5. The tables in the notes are written by script from those outputs.

The release commit must not touch `src`: record the numbers, then check
`git diff <measured commit> HEAD -- src` is empty.

## Pitfalls (contains: pitfall)

- **The version string does not date anything between releases.**  All 35
  commits after v0.9.6 reported `0.9.6`, and the clock-profile exporter did
  not exist at the tag.  Downstream files stamped "pllsim 0.9.6, commit X"
  are dated by X — and X can be a pull-request head that squash-merging left
  out of `main` (67fe1c7 is #67's head; only `refs/pull/67/head` has it).
- **The annotated tag loses every line that starts with `#`.**  `auto-release`
  runs `git tag -a -F notes.md`, and git's default cleanup strips them: the
  Markdown headings go, in every release so far.  The GitHub release body
  keeps them.  So no prose line in the notes may *begin* with `#90 ...`.
  Checked for v0.9.7 by making the tag in a scratch repository: 19 headings
  lost, nothing else.  Not fixed (it is in `ci.yml`).
- **A release body is capped at 125,000 characters**; v0.9.7's notes are
  43 kB.  The tag is pushed before the release is created, so a body over
  the cap would leave a tag with no release.
- **The deck's "N releases" is the tag count when the deck is built**, which
  is before the release it ships in is tagged.  v0.9.7's deck says 18.
- **A stored column is not a measurement.**  `presets.BENCHMARKS`'
  time-domain figures are typed; two were stale at v0.9.6 with nothing to
  notice (Gao 139 for a run printing 122, Elshazly 415 for 412).
- **`simulate()` twice on one object is two different runs** where a
  calibrator carries state (140.11 then 132.21 fs on the bang-bang ADPLL,
  same seed).  Build the preset afresh for every figure that goes in a table.
- **Bit-identical is per environment.**  Say which (interpreter, numpy,
  numba) beside any such claim.
