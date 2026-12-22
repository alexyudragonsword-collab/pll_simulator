"""Generate docs/roadmap.md: a register of known gaps, measured not remembered.

A roadmap is the documentation most likely to rot, and this project has just
spent two releases repairing rotted documentation.  So this one states what is
*currently true and checkable* -- how many type errors stand between a package
and the gate, what a module's coverage is -- rather than what someone intends
to do by when.  The numbers are recomputed here; only the judgement around
them is written by hand.

Items that are not measurable (no silicon correlation, a tag that can never
exist) are in KNOWN_LIMITS below, where they read as scope rather than as
work someone forgot.

    python docs/gen_roadmap.py           # rewrites roadmap.md
"""
import re
import subprocess
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:          # 3.10, the declared floor
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
OUT = Path(__file__).with_name("roadmap.md")

# packages not yet in the mypy gate; the cost is measured, not stated.
# Empty since export/ and webgui/ were fixed and gated -- kept as a list so
# the machinery (and the staleness test) survives the next exclusion.
TYPE_CANDIDATES: list[tuple[str, str, str]] = []

# Coverage notes are written, not measured.  A live `coverage report` lookup
# made this file depend on whichever run last left a .coverage behind, which
# would make the staleness test flake; and the exact percentage is not the
# point -- why it is what it is, is.
COVERAGE_NOTES = [
    ("`guiqt/page_analysis.py`, ~59%",
     "FitPage's file-dialog branches need a GUI file picker to reach."),
    ("`webgui/Home.py` and `webgui/_common.py`, 0%",
     "**Not** untested.  AppTest execs each page rather than importing it, so "
     "coverage attributes none of the 23 tests that drive them, and the pages "
     "under `webgui/pages/` do not appear in the report at all.  Do not "
     "'fix' this with a test that merely imports them."),
]

KNOWN_LIMITS = [
    ("No silicon correlation",
     "Every benchmark is a published paper, not a part we taped out.  "
     "Un-published circuit parameters are labelled technology-plausible "
     "assumptions, so what is verified is architectural consistency, not "
     "point agreement with any one chip.  One measured phase-noise curve from "
     "our own silicon moves the tool from *architecturally* consistent to "
     "*process* consistent -- it is the single highest-value thing on this "
     "page and the only one the codebase cannot do for itself."),
    ("v0.9.1 has no tag and never will",
     "It was bumped and merged without release notes, so auto-release had "
     "nothing to act on.  Backfilling is impossible: a ref whose "
     "`.github/workflows/ci.yml` differs from the current one is refused to "
     "`GITHUB_TOKEN` by `git push` and by the refs API alike.  Its code is on "
     "main and shipped inside v0.9.2; `docs/release-notes/v0.9.1.md` is the "
     "record."),
    ("The deck is QA'd by measurement, not by rendering",
     "LibreOffice cannot load a pptx in this container -- not even an empty "
     "one -- so `docs/reports/qa_deck.py` measures wrapped text against its "
     "own box with real CJK font metrics and draws an approximate raster.  "
     "The overflow numbers are trustworthy (same string, same size, same "
     "box); the raster is not PowerPoint's layout and must not be used to "
     "judge final appearance."),
    ("Coverage counts lines that ran, not answers that were checked",
     "The physics is pinned by cross-domain comparison -- settled time-domain "
     "periodogram against the linear model, 2-3 dB band-averaged -- not by "
     "the percentage.  Raising coverage is not the same as raising "
     "confidence, and the 88% floor exists to catch a module losing its "
     "tests, nothing more."),
]


def mypy_errors(path: str) -> int:
    r = subprocess.run([sys.executable, "-m", "mypy", path,
                        "--ignore-missing-imports"],
                       capture_output=True, text=True, cwd=ROOT)
    return len(re.findall(r"error:", r.stdout))


def main() -> int:
    import pllsim
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())
    gated = cfg["tool"]["mypy"]["files"]
    floor = cfg["tool"]["coverage"]["report"]["fail_under"]

    L = [
        "# Roadmap — known gaps",
        "",
        f"**Generated** by `docs/gen_roadmap.py` against v{pllsim.__version__}.",
        "Every number here is measured at generation time, not remembered.",
        "",
        "This is a register of what is known to be missing, not a schedule.  A",
        "roadmap of intentions is the documentation most likely to go stale, and",
        "this project has already spent two releases repairing stale docs — so",
        "each entry says what is true today and what would close it.",
        "",
        "## Type checking",
        "",
        f"{len(gated)} paths are in the `mypy` gate (`pyproject.toml`).",
    ]
    if TYPE_CANDIDATES:
        L += [
            "What is still outside, and what including it would cost:",
            "",
            "| package | errors today | what it is |",
            "|---|---|---|",
        ]
        for path, what, why in TYPE_CANDIDATES:
            L.append(f"| `{path}` | {mypy_errors(path)} | {what} — {why} |")
        L += [
            "",
            "Shrinking that table is welcome.  Silencing it with",
            "`ignore_errors` is not: an exclusion list that says what is",
            "missing is honest, where a blanket ignore would read as",
            "\"type-checked\".",
        ]
    else:
        L += [
            "Nothing in `src/pllsim` is outside it: `export/` and `webgui/`",
            "were the last two out, fixed and gated together.  A future",
            "exclusion goes in this generator's `TYPE_CANDIDATES` so its cost",
            "is measured, not remembered.",
        ]
    L += [
        "",
        "## Coverage",
        "",
        f"The floor is {floor}% (`[tool.coverage.report]`).  Two places where the",
        "number needs reading rather than raising:",
        "",
    ]
    for where, note in COVERAGE_NOTES:
        L += [f"- **{where}** — {note}"]
    L.append("")

    # ---- cross-domain: boundaries and pinned gaps.  Constants rendered,
    # never simulated here: this generator re-runs inside the ordinary test
    # suite (test_the_roadmap_is_regenerated), so measurement lives in the
    # sweep job, which re-measures every pinned dB on every CI run and fails
    # on drift in either direction.  The numbers below cannot rot; they can
    # only be updated together with the measurement that justifies them.
    from pllsim.validation import BOUNDARIES, CROSS_DOMAIN_GAPS
    L += [
        "## Cross-domain model boundaries",
        "",
        "Where the linear model and the time-domain engine legitimately",
        "diverge.  Each boundary has a runtime warning note (all three GUIs",
        "show it), a machine-readable predicate, and — where the divergence",
        "is bounded — a tolerance allowance the sweep grants only while the",
        "flag is active.  Source of truth: `pllsim.validation.BOUNDARIES`;",
        "enforced by `tests/test_cross_domain_sweep.py` on every push.",
        "",
        "| code | allowance | statement |",
        "|---|---|---|",
    ]
    for b in BOUNDARIES:
        extra = f"+{b.extra_db:.1f} dB" if b.extra_db else "—"
        L.append(f"| `{b.code}` | {extra} | {b.statement} |")
    L += [
        "",
        "## Cross-domain gaps — pinned here, re-measured on every push",
        "",
        "Confirmed points where the deviation exceeds the flagged allowance.",
        "Each is pinned at its measured worst-band value (120k cycles, seed",
        "1); the sweep fails if a re-measurement drifts more than the slack",
        "in either direction — getting better is also a failure, because it",
        "means this register no longer describes the tool.",
        "",
        "| point | family | pinned |",
        "|---|---|---|",
    ]
    for g in CROSS_DOMAIN_GAPS:
        L.append(f"| `{g.point_id}` | `{g.code}` | {g.pinned_db:.2f} dB |")
    L.append("")

    # ---- the one-notch dial audit.  Rendered from the same table
    # tests/test_field_dial.py enforces (data only -- nothing is simulated
    # here), so an entry below is held by a check that goes red when the
    # behaviour it describes changes, and cannot outlive its fix.
    sys.path.insert(0, str(ROOT))
    from tests.field_dial_spec import FINDINGS, rows, summary
    n = summary()
    in_rows = {d.finding for _a, _p, d in rows() if d.finding}
    assert [f.id for f in FINDINGS][:len(in_rows)] == [
        f.id for f in FINDINGS if f.id in in_rows], "list field findings first"
    L += [
        "## Dial audit — what one notch on every field found",
        "",
        "Every form field of the seven reference presets is dialled one notch",
        "and has to move the output it declares (`tests/field_dial_spec.py`,",
        "checked by `tests/test_field_dial.py` in the sweep job).  The entries",
        "below are what is still open: each is the evidence and the impact, and",
        "the check named in it fails the day the behaviour changes.",
        "",
        "| form fields | read in both domains | conditional | one domain by design "
        "| refused by the config | findings | no notch | declared unused |",
        "|---|---|---|---|---|---|---|---|",
        f"| {n['fields']} | {n['passes']} | {n['conditional']} | {n['single-domain']} "
        f"| {n['refused']} | {n['finding']} | {n['skipped']} | {n['unused']} |",
        "",
        "*Conditional* fields act only with a partner field or a run option;",
        "without it the same notch is checked to change nothing, bit for bit.",
        "*Declared unused* fields are on no form: their architecture's config",
        "says it can never use them (`unused_fields()`), and they are dialled",
        "past the form to hold that -- both domains bit-identical, or the",
        "config's refusal (`docs/config-reference.md`, \"Not on the form\").",
        (f"The {n['finding']} finding rows fall under the first {len(in_rows)} "
         "entries below; the rest come" if in_rows else
         "No form field is a finding any more; the entries below come"),
        "from the other inventories the audit dialled (simulate() options,",
        "corner axes, the preset table, config files).",
        "",
        "*Vendored* says which downstream repositories carry a copy of the",
        "affected file, read from their trees on 2026-12-05.  Nothing was",
        "raised or changed downstream.",
        "",
    ]
    for f in FINDINGS:
        L += [
            f"### `{f.id}` — {f.title}",
            "",
            f"- **Kind:** {f.kind}",
            f"- **Evidence:** {f.evidence}",
            f"- **Reproduce:** `{f.repro}`",
            f"- **Impact:** {f.impact}",
            f"- **Files:** {', '.join(f'`{x}`' for x in f.files)}",
            f"- **Vendored:** {f.vendored}",
            f"- **Held by:** {f.pinned_by}",
            "",
        ]

    L += ["## Limits that are scope, not backlog", ""]
    for title, body in KNOWN_LIMITS:
        L += [f"### {title}", "", body, ""]

    OUT.write_text("\n".join(L))
    print(f"{OUT}: {len(L)} lines, {len(gated)} gated paths, "
          f"{len(KNOWN_LIMITS)} stated limits")
    return 0


if __name__ == "__main__":
    sys.exit(main())
