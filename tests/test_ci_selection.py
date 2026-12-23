"""What each CI leg selects, read from the workflow rather than remembered.

`fine_heavy` exists because the interpreted + coverage leg ran out of its
budget (see the comment in ci.yml).  A marker that takes tests out of a job
is also the cheapest way there is to stop running a test without anyone
deciding to, so this file holds it to what was decided: which tests carry
it, and which one job leaves them out.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text()

#: every test function that carries the marker.  Adding one is a decision
#: about what the coverage job no longer sees: make it here, in the open.
FINE_HEAVY = {
    "test_appbridge.py::test_spur_spectrum_m_reaches_the_engine_and_says_when_it_cannot",
    "test_boundaries.py::test_fine_run_does_not_claim_the_spur_is_absent",
    "test_conventions.py::test_reference_spur_matches_the_time_domain",
    "test_cppll_doubler.py::test_line_matches_the_oversampled_run",
    "test_cppll_doubler.py::test_reference_rate_reading_on_the_stock_loop",
    "test_cppll_doubler.py::test_reference_rate_reading_says_what_it_is",
    "test_guiqt_smoke.py::test_spurs_measured_spectrum_reaches_past_the_reference_edge",
    "test_guiqt_smoke.py::test_spurs_page_compares_the_reference_spur",
    "test_guiqt_smoke.py::test_spurs_page_says_why_a_sampling_loop_has_no_reference_spur",
    "test_guiqt_smoke.py::test_workbench_fine_oversample_reaches_the_engine",
    "test_guiutil.py::test_ref_spur_comparison_matches_the_analytic_model",
}


def _marked(marker: str) -> set[str]:
    """Functions decorated ``@pytest.mark.<marker>``, and every test of a
    module whose ``pytestmark`` names it."""
    found = set()
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text())
        whole = any(
            isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in n.targets)
            and f"mark.{marker}" in ast.unparse(n.value)
            for n in tree.body)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                continue
            if whole or any(ast.unparse(d).startswith(f"pytest.mark.{marker}")
                            for d in node.decorator_list):
                found.add(f"{path.name}::{node.name}")
    return found


def _selections() -> list[tuple[str, str]]:
    """(the -m expression, the rest of the command, continuation lines
    included) of every pytest run in the workflow."""
    runs = []
    for m in re.finditer(r'pytest tests/ -m "([^"]+)"', CI):
        rest = []
        for line in CI[m.end():].split("\n"):
            rest.append(line)
            if not line.rstrip().endswith("\\"):
                break
        runs.append((m.group(1), "\n".join(rest)))
    assert len(runs) == 4, runs      # sweep, floor, interpreted, compiled
    return runs


def test_the_marker_is_on_the_tests_that_were_chosen():
    assert _marked("fine_heavy") == FINE_HEAVY
    # and the reader above can see a marker at all: the sweep modules mark
    # themselves whole, which is the other way a marker gets applied
    assert "test_cross_domain_sweep.py::test_point" in _marked("sweep")
    assert "test_field_dial.py::test_summary_counts" in _marked("sensitivity")


def test_only_the_coverage_leg_leaves_them_out():
    """One job deselects them -- the one that measures coverage on the
    interpreted kernels -- and every other main-suite job runs them."""
    without = [(m, rest) for m, rest in _selections() if "fine_heavy" in m]
    assert len(without) == 1, without
    expr, rest = without[0]
    assert expr == "not sweep and not sensitivity and not fine_heavy"
    assert "--cov=pllsim" in rest
    full = [m for m, _ in _selections() if m == "not sweep and not sensitivity"]
    assert len(full) == 2, _selections()      # 3.12 compiled, 3.10 floor


def test_the_leg_that_leaves_them_out_is_the_interpreted_one():
    """The deselection sits in the PLLSIM_JIT=0 branch; the compiled branch
    of the same step keeps the full selection."""
    step = CI[CI.index('if [ "${PLLSIM_JIT}" = "0" ]; then'):]
    interp, compiled = re.split(r"\n\s*else\n", step, maxsplit=1)
    compiled = re.split(r"\n\s*fi\n", compiled, maxsplit=1)[0]
    assert compiled.count("pytest tests/") == 1 == interp.count("pytest tests/")
    assert "not fine_heavy" in interp and "--cov=pllsim" in interp
    assert "fine_heavy" not in compiled and "--cov" not in compiled
    assert "PLLSIM_JIT: ${{ matrix.python-version == '3.11' && '0' || '1' }}" in CI


def test_the_marker_is_registered():
    """An unregistered marker is a typo pytest only warns about -- and a
    typo here is a test that silently runs everywhere or nowhere."""
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert '"fine_heavy: ' in pyproject
