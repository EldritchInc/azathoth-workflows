"""Tests for the check that every workflow says how far it is trusted and what it touches.

Each test lays out a throwaway repository with the workflows given, and,
where it needs one, a throwaway azathoth-tools beside it, and runs the
checker over them, as `make check` and CI run it over this one.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]

CHECKER = ROOT / ".github" / "scripts" / "check_workflows.py"

DEFINITION = b'{"metadata": {"name": "triage"}}\n'

DIGEST = f"sha256:{hashlib.sha256(DEFINITION).hexdigest()}"

TOOL_DIGEST = "sha256:" + "1" * 64


def workflow(
    root: Path,
    name: str,
    trust: object,
    *,
    files: tuple[str, ...] = ("workflow.json", "README.md", "trust.json"),
    definition: bytes = DEFINITION,
) -> None:
    """Lay out one workflow's folder, with the files named, and its trust as given."""

    folder = root / "workflows" / name
    folder.mkdir(parents=True)

    if "workflow.json" in files:
        (folder / "workflow.json").write_bytes(definition)
    if "README.md" in files:
        (folder / "README.md").write_text(f"# {name}\n", encoding="utf-8")
    if "trust.json" in files:
        (folder / "trust.json").write_text(json.dumps(trust), encoding="utf-8")


def published(
    tools: Path,
    name: str,
    inputs: tuple[str, ...] | None = None,
    **trust: object,
) -> None:
    """Lay out one tool's trust in a throwaway azathoth-tools, and its inputs if any are given."""

    folder = tools / "tools" / name
    folder.mkdir(parents=True)

    if inputs is not None:
        schema = {"type": "object", "properties": {each: {} for each in inputs}}
        document = {"definition": {"name": name, "input_schema": {"json_schema": schema}}}
        (folder / "tool.json").write_text(json.dumps(document), encoding="utf-8")

    declared = {
        "tier": "reviewed",
        "digest": TOOL_DIGEST,
        "side_effects": ["read"],
        "data_labels": ["public", "internal"],
        "reviewed_by": "eris",
        **trust,
    }
    (folder / "trust.json").write_text(json.dumps(declared), encoding="utf-8")


def calling(
    name: str = "sql_query",
    **entry: object,
) -> dict[str, object]:
    """Return a tool from azathoth-tools, as a workflow lists it."""

    return {
        "name": name,
        "source": "azathoth-tools",
        "tier": "reviewed",
        "digest": TOOL_DIGEST,
        **entry,
    }


def trusted(
    **changes: object,
) -> dict[str, object]:
    """Return a reviewed workflow's trust, calling one reviewed tool and one standard one."""

    return {
        "tier": "reviewed",
        "digest": DIGEST,
        "tools": [calling(), {"name": "word_count", "source": "standard"}],
        "side_effects": ["read", "spend"],
        "data_labels": ["public"],
        "reviewed_by": "eris",
        **changes,
    }


def check(
    root: Path,
    tools: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the checker over a repository, against azathoth-tools when one is given."""

    arguments = [sys.executable, str(CHECKER), str(root)]

    if tools is not None:
        arguments += ["--tools", str(tools)]

    return subprocess.run(arguments, capture_output=True, text=True, encoding="utf-8", check=False)


def problems(
    root: Path,
    tools: Path | None = None,
) -> list[str]:
    """Return what the checker found wrong, one line each, after asserting it failed."""

    checked = check(root, tools)

    assert checked.returncode == 1, checked.stdout

    return checked.stderr.splitlines()[:-1]


@pytest.fixture
def repository(
    tmp_path: Path,
) -> Path:
    """Return an empty workflows repository."""

    (tmp_path / "workflows").mkdir()

    return tmp_path / ""


@pytest.fixture
def tools(
    tmp_path_factory: pytest.TempPathFactory,
) -> Path:
    """Return an azathoth-tools holding a reviewed sql_query."""

    root = tmp_path_factory.mktemp("azathoth-tools")
    published(root, "sql_query")

    return root


def test_this_repositorys_workflows_are_all_declared() -> None:
    assert check(ROOT).returncode == 0


def test_a_repository_without_workflows_passes(
    repository: Path,
) -> None:
    checked = check(repository)

    assert checked.returncode == 0
    assert checked.stdout == "No workflow yet.\n"


def test_a_workflow_declared_in_full_passes_and_says_its_tools_were_not_checked(
    repository: Path,
) -> None:
    workflow(repository, "triage", trusted())

    checked = check(repository)

    assert checked.returncode == 0, checked.stderr
    assert checked.stdout == (
        "1 workflow says how far it is trusted and what it touches.\n"
        "Their tools were not checked against azathoth-tools; pass --tools to check them.\n"
    )


def test_a_workflow_checked_against_azathoth_tools_passes(
    repository: Path,
    tools: Path,
) -> None:
    workflow(repository, "triage", trusted())

    checked = check(repository, tools)

    assert checked.returncode == 0, checked.stderr
    assert "--tools" not in checked.stdout


def test_a_workflow_is_trusted_no_further_than_its_least_trusted_tool(
    repository: Path,
) -> None:
    workflow(repository, "triage", trusted(tier="official"))
    workflow(
        repository,
        "intake",
        trusted(tools=[calling(tier="community")]),
    )

    assert problems(repository) == [
        "workflows/intake: a reviewed workflow calls sql_query, a community tool; it is trusted "
        "no further than its least-trusted tool.",
        "workflows/triage: an official workflow calls sql_query, a reviewed tool; it is trusted "
        "no further than its least-trusted tool.",
    ]


def test_a_standard_tool_is_official_and_names_nothing_more(
    repository: Path,
) -> None:
    workflow(
        repository,
        "triage",
        trusted(tier="official", tools=[{"name": "word_count", "source": "standard"}]),
    )
    workflow(
        repository,
        "intake",
        trusted(tools=[{"name": "word_count", "source": "standard", "tier": "community"}]),
    )

    assert problems(repository) == [
        "workflows/intake: standard tool word_count names tier; it is official, and versioned "
        "with Azathoth.",
    ]


def test_a_tool_from_anywhere_else_fails(
    repository: Path,
) -> None:
    workflow(repository, "triage", trusted(tools=[{"name": "fetch", "source": "my-laptop"}]))

    assert problems(repository) == [
        "workflows/triage: tool fetch comes from 'my-laptop', not standard or azathoth-tools.",
    ]


def test_a_listed_tool_must_match_azathoth_tools(
    repository: Path,
    tools: Path,
) -> None:
    workflow(
        repository,
        "triage",
        trusted(tools=[calling(digest="sha256:" + "2" * 64), calling("sql_execute")]),
    )

    assert problems(repository, tools) == [
        f"workflows/triage: tool sql_query's digest is not azathoth-tools' {TOOL_DIGEST}.",
        "workflows/triage: tool sql_execute is not in azathoth-tools.",
    ]


def test_a_tools_tier_in_azathoth_tools_wins(
    repository: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    demoted = tmp_path_factory.mktemp("azathoth-tools")
    published(demoted, "sql_query", tier="community", reviewed_by=None)
    workflow(repository, "triage", trusted())

    assert problems(repository, demoted) == [
        "workflows/triage: tool sql_query is community in azathoth-tools, not reviewed.",
    ]


def test_a_workflow_declares_everything_its_tools_do(
    repository: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    sending = tmp_path_factory.mktemp("azathoth-tools")
    published(sending, "sql_query", side_effects=["read", "send", "delete"])
    workflow(repository, "triage", trusted())

    assert problems(repository, sending) == [
        "workflows/triage: tool sql_query declares send, delete, which the workflow does not.",
    ]


def test_a_workflow_passes_a_tool_only_data_it_accepts(
    repository: Path,
    tools: Path,
) -> None:
    workflow(repository, "triage", trusted(data_labels=["public", "restricted"]))

    assert problems(repository, tools) == [
        "workflows/triage: tool sql_query does not accept restricted data.",
    ]


def test_the_rules_a_tool_keeps_hold_for_a_workflow_too(
    repository: Path,
) -> None:
    declared = trusted(tier="community", digest="sha256:" + "0" * 64, side_effects=["launch"])
    del declared["data_labels"]
    workflow(repository, "triage", declared, files=("workflow.json", "trust.json"))

    assert problems(repository) == [
        "workflows/triage: has no README.md.",
        "workflows/triage: trust.json has no data_labels.",
        f"workflows/triage: digest does not match workflow.json, whose digest is {DIGEST}.",
        "workflows/triage: side_effects names 'launch', not one of read, write, delete, send or "
        "spend.",
        "workflows/triage: a community workflow has not been reviewed; its reviewed_by is null.",
    ]


def stepping(
    *steps: tuple[str, str, tuple[str, ...]],
) -> bytes:
    """Return a workflow document whose steps each call a tool, by ID, tool and input names."""

    document = {
        "metadata": {"name": "triage"},
        "steps": [
            {
                "id": step_id,
                "specification": {"requirement": {"name": tool, "version": "1.0.0"}},
                "inputs": [{"name": each, "source": {"value": 1}} for each in inputs],
            }
            for step_id, tool, inputs in steps
        ],
    }

    return json.dumps(document).encode("utf-8")


def digested(
    definition: bytes,
) -> str:
    """Return the digest a workflow's trust names for its document."""

    return f"sha256:{hashlib.sha256(definition).hexdigest()}"


@pytest.fixture
def defined(
    tmp_path_factory: pytest.TempPathFactory,
) -> Path:
    """Return an azathoth-tools holding a reviewed sql_query, whose definition names its inputs."""

    root = tmp_path_factory.mktemp("azathoth-tools")
    published(root, "sql_query", ("query", "limit"))

    return root


def test_a_step_passing_only_inputs_its_tool_names_passes(
    repository: Path,
    defined: Path,
) -> None:
    definition = stepping(("s1", "sql_query", ("query", "limit")))
    workflow(
        repository,
        "triage",
        trusted(digest=digested(definition), tools=[calling()]),
        definition=definition,
    )

    assert check(repository, defined).returncode == 0


def test_a_step_passing_an_input_its_tool_does_not_name_fails(
    repository: Path,
    defined: Path,
) -> None:
    definition = stepping(
        ("s1", "sql_query", ("query", "_apiKey")), ("s2", "sql_query", ("qeury",))
    )
    workflow(
        repository,
        "triage",
        trusted(digest=digested(definition), tools=[calling()]),
        definition=definition,
    )

    assert problems(repository, defined) == [
        "workflows/triage: step s1 passes _apiKey to sql_query, whose definition names no such "
        "input.",
        "workflows/triage: step s2 passes qeury to sql_query, whose definition names no such "
        "input.",
    ]


def test_a_step_calling_a_tool_azathoth_tools_has_no_definition_for_fails(
    repository: Path,
    tools: Path,
) -> None:
    definition = stepping(("s1", "sql_query", ("query",)))
    workflow(
        repository,
        "triage",
        trusted(digest=digested(definition), tools=[calling()]),
        definition=definition,
    )

    assert problems(repository, tools) == [
        "workflows/triage: tool sql_query has no tool.json in azathoth-tools.",
    ]


def test_a_standard_tools_inputs_are_the_ones_azathoth_defines(
    repository: Path,
    defined: Path,
) -> None:
    definition = stepping(
        ("s1", "json_select", ("value", "path")), ("s2", "json_select", ("value", "query"))
    )
    workflow(
        repository,
        "triage",
        trusted(digest=digested(definition), tools=[{"name": "json_select", "source": "standard"}]),
        definition=definition,
    )

    assert problems(repository, defined) == [
        "workflows/triage: step s2 passes query to json_select, whose definition names no such "
        "input.",
    ]


def test_inputs_are_not_checked_without_azathoth_tools(
    repository: Path,
) -> None:
    definition = stepping(("s1", "sql_query", ("_apiKey",)))
    workflow(
        repository,
        "triage",
        trusted(digest=digested(definition), tools=[calling()]),
        definition=definition,
    )

    assert check(repository).returncode == 0


def azathoth_tools() -> Path:
    """Return azathoth-tools, where CI checks it out or a contributor clones it."""

    named = os.environ.get("AZATHOTH_TOOLS")
    candidates = (
        [Path(named)] if named else [ROOT / "azathoth-tools", ROOT.parent / "azathoth-tools"]
    )

    for candidate in candidates:
        if (candidate / "tools").is_dir():
            return candidate

    pytest.fail("Checking inputs needs a checkout of azathoth-tools; see CONTRIBUTING.md.")


def test_this_repositorys_workflows_pass_their_tools_only_inputs_they_name() -> None:
    checked = check(ROOT, azathoth_tools())

    assert checked.returncode == 0, checked.stderr


def test_trust_md_names_every_rule() -> None:
    policy = " ".join((ROOT / "TRUST.md").read_text(encoding="utf-8").split())

    for name in (
        "## official",
        "## reviewed",
        "## community",
        "`read`",
        "`write`",
        "`delete`",
        "`send`",
        "`spend`",
        "`public`",
        "`internal`",
        "`restricted`",
        "`tools`",
        "`standard`",
        "`azathoth-tools`",
        "no further than its least-trusted tool",
        "## Changing Tier",
        "## A Workflow That Says Less Than It Does",
        "## The Inputs It Passes",
        "](https://github.com/EldritchInc/azathoth-tools/blob/main/TRUST.md)",
    ):
        assert name in policy, name
