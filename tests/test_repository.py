"""Tests that the repository says what it holds, how a workflow is laid out, and its license."""

from pathlib import Path

ROOT = Path(__file__).parents[1]


def text(
    name: str,
) -> str:
    """Return one of the repository's documents, its lines joined."""

    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def test_the_readme_says_what_a_workflow_is_and_how_to_import_one() -> None:
    readme = text("README.md")

    for words in (
        "# Azathoth Workflows",
        "`workflows/<name>/workflow.json`",
        "`workflows/<name>/README.md`",
        "azathoth workflow import workflows/<name>/workflow.json",
        "azathoth tool import",
        "official",
        "reviewed",
        "community",
        "no further than the tools it calls",
        "](TRUST.md)",
        "](CONTRIBUTING.md)",
        "](https://github.com/EldritchInc/azathoth)",
        "](https://github.com/EldritchInc/azathoth-tools)",
    ):
        assert words in readme, words


def test_it_is_mit_licensed_by_eldritch() -> None:
    assert text("LICENSE").startswith("MIT License Copyright (c) 2026 Eldritch, Inc.")
    assert "MIT" in text("README.md")


def test_every_gate_runs_with_the_settings_azathoth_uses() -> None:
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    for setting in (
        "line-length = 100",
        'target-version = "py311"',
        "strict = true",
        'testpaths = ["tests"]',
    ):
        assert setting in project, setting

    requirements = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").split()

    assert requirements == ["azathoth-ai[mcp]>=1.7.3", "mypy", "pytest", "ruff"]
