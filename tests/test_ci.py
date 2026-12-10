"""Tests that CI runs every gate, and checks each pull request's commits for sign-offs.

The workflow is read as text: the `quality` job lints, formats, type-checks
and tests, as `make check` does, and the `sign-off` job checks each commit a
pull request brings, as Azathoth's own CI does.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parents[1]

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

GATES = (
    "python -m ruff check .",
    "python -m ruff format --check .",
    "python -m mypy tests .github/scripts",
    "python -m pytest",
    "python .github/scripts/check_workflows.py",
)
"""What every gate runs, in order."""

SIGN_OFF = (
    "run: python3 .github/scripts/check_sign_off.py "
    '"${{ github.event.pull_request.base.sha }}..${{ github.event.pull_request.head.sha }}"'
)


def job(
    name: str,
) -> str:
    """Return the text of one job, up to the next job or the end of the workflow."""

    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(rf"^  {re.escape(name)}:\n(?P<body>(?:(?:    .*)?\n)*)", text, re.MULTILINE)

    assert match is not None, f"ci.yml has no job {name}"

    return match.group("body")


def test_ci_runs_on_pull_requests_and_on_pushes_to_main() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "on:\n  push:\n    branches:\n      - main\n  pull_request:\n" in workflow
    assert "permissions:\n  contents: read\n" in workflow


def test_the_quality_job_runs_every_gate_in_order() -> None:
    quality = job("quality")
    found = [quality.index(f"run: {gate}") for gate in GATES]

    assert found == sorted(found)
    assert "run: python -m pip install -r requirements-dev.txt" in quality


def test_make_check_runs_the_same_gates() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    check = makefile.split("\ncheck:\n", 1)[1].split("\n\n", 1)[0]

    assert [line.strip() for line in check.splitlines()] == list(GATES)


def test_ci_checks_out_azathoth_tools_for_the_tests_after_the_gates_that_read_code() -> None:
    quality = job("quality")
    checkout = quality.index("repository: EldritchInc/azathoth-tools")

    assert "path: azathoth-tools" in quality
    assert quality.index("run: python -m mypy tests .github/scripts") < checkout
    assert checkout < quality.index("run: python -m pytest")


def test_ci_checks_each_listed_tool_against_azathoth_tools() -> None:
    quality = job("quality")

    assert "run: python .github/scripts/check_workflows.py --tools azathoth-tools" in quality


def test_a_pull_request_checks_that_each_of_its_commits_is_signed_off() -> None:
    sign_off = job("sign-off")

    assert "if: github.event_name == 'pull_request'" in sign_off
    assert "fetch-depth: 0" in sign_off
    assert SIGN_OFF in sign_off


def test_the_checker_is_azathoths_own() -> None:
    checker = (ROOT / ".github" / "scripts" / "check_sign_off.py").read_text(encoding="utf-8")

    assert checker.startswith(
        '"""Check that every commit in a range is signed off by its author (the DCO).'
    )
    assert 'EXEMPT_AUTHORS: Final = frozenset({"dependabot[bot]"})' in checker
