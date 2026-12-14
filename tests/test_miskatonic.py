"""Tests that miskatonic is the workflow its README and trust.json say it is.

Each test reads the workflow document as Azathoth reads it, and checks one
thing it promises: the request it takes, the tools it calls are the ones its
trust names, its drafter and its judge are different models, every citation
is checked and kept, nothing loops or retries, and no key is anywhere in its
folder.
"""

import json
import re
from pathlib import Path
from typing import Any, Final

from azathoth.prompting import CitationPolicy, ContextPromptStrategySpec, FixedModelSelection
from azathoth.tools import mcp_schema_digest
from azathoth.workflows import (
    ToolStepSpecification,
    WorkflowConstantValue,
    WorkflowContextReference,
    WorkflowSpecification,
    WorkflowStepSpecification,
    WorkflowValueReference,
    decode_workflow_document,
)

ROOT: Final = Path(__file__).parents[1]

FOLDER: Final = ROOT / "workflows" / "miskatonic"

FIXTURES: Final = ROOT / "tests" / "fixtures" / "miskatonic"

SOURCES: Final = ("revenue", "net_income", "profile", "changes", "cpi")

PIPEWORX: Final = (
    "pipeworx_company_facts",
    "pipeworx_entity_profile",
    "pipeworx_recent_changes",
    "pipeworx_fred_get_series",
)

REQUEST: Final = WorkflowContextReference(event_type="workflow.input.received", field_name="input")


def workflow() -> WorkflowSpecification:
    """Return the workflow, as `azathoth workflow import` reads it."""

    return decode_workflow_document((FOLDER / "workflow.json").read_text(encoding="utf-8"))


def trust() -> dict[str, object]:
    """Return what the workflow declares of itself."""

    found: dict[str, object] = json.loads((FOLDER / "trust.json").read_text(encoding="utf-8"))

    return found


def tool_steps() -> list[tuple[WorkflowStepSpecification, ToolStepSpecification]]:
    """Return each step that calls a tool, with what it asks for."""

    return [
        (step, step.specification)
        for step in workflow().steps
        if isinstance(step.specification, ToolStepSpecification)
    ]


def prompt(
    name: str,
) -> tuple[WorkflowStepSpecification, ContextPromptStrategySpec]:
    """Return the prompt step of one name, with its specification."""

    (found,) = [
        (step, step.specification)
        for step in workflow().steps
        if isinstance(step.specification, ContextPromptStrategySpec)
        and step.specification.metadata.name == name
    ]

    return found


def producer(
    step: WorkflowStepSpecification,
    name: str,
) -> WorkflowStepSpecification:
    """Return the step one input of a step is bound to the output of."""

    (binding,) = [each for each in step.inputs if each.name == name]
    source = binding.source

    assert isinstance(source, WorkflowValueReference), name

    (found,) = [each for each in workflow().steps if each.id == source.producer_step_id]

    return found


# What it calls


def test_it_is_the_workflow_its_folder_is_named_for() -> None:
    assert workflow().metadata.name == "miskatonic"
    assert workflow().metadata.version == "1.1.0"


def test_it_takes_a_company_and_a_question_and_says_so() -> None:
    assert workflow().input_schema == {
        "type": "object",
        "properties": {
            "company": {
                "type": "string",
                "minLength": 1,
                "description": "The company's ticker, such as AAPL, or its CIK.",
            },
            "question": {
                "type": "string",
                "minLength": 1,
                "description": "What to answer about it, from its filings, profile, recent "
                "changes and US consumer prices.",
            },
        },
        "required": ["company", "question"],
        "additionalProperties": False,
    }


def test_it_reads_the_company_and_the_question_from_the_request_with_json_select() -> None:
    drafter, _ = prompt("draft")

    for field in ("company", "question"):
        read = producer(drafter, field)
        specification = read.specification

        assert isinstance(specification, ToolStepSpecification)
        assert (specification.requirement.name, specification.requirement.version) == (
            "json_select",
            "1.0.0",
        )
        assert {binding.name: binding.source for binding in read.inputs} == {
            "value": REQUEST,
            "path": WorkflowConstantValue(value=[field]),
        }
        assert [(output.name, output.path) for output in read.outputs] == [(field, ("value",))]


def test_its_trust_names_exactly_the_tools_its_steps_call() -> None:
    listed = trust()["tools"]

    assert isinstance(listed, list)
    assert sorted(entry["name"] for entry in listed) == sorted(
        {specification.requirement.name for _, specification in tool_steps()}
    )


def test_it_calls_pipeworx_over_mcp_and_its_own_tools_as_processes() -> None:
    for _, specification in tool_steps():
        requirement = specification.requirement
        runtime = "mcp" if requirement.name in PIPEWORX else "process"

        assert requirement.runtime == runtime, requirement.name


def test_it_asks_pipeworx_four_things_about_the_company_and_one_about_prices() -> None:
    asked = [
        (specification.requirement.name, step)
        for step, specification in tool_steps()
        if specification.requirement.name in PIPEWORX
    ]
    drafter, _ = prompt("draft")
    company = producer(drafter, "company")

    assert [name for name, _ in asked] == [
        "pipeworx_company_facts",
        "pipeworx_company_facts",
        "pipeworx_entity_profile",
        "pipeworx_recent_changes",
        "pipeworx_fred_get_series",
    ]

    for name, step in asked[:4]:
        given = [binding for binding in step.inputs if binding.name in ("company", "value")]

        assert [producer(step, binding.name).id for binding in given] == [company.id], name

    _, prices = asked[4]

    assert {binding.name: binding.source for binding in prices.inputs} == {
        "series_id": WorkflowConstantValue(value="CPIAUCSL"),
        "limit": WorkflowConstantValue(value=15),
    }


def test_it_asks_for_prices_with_the_fred_tool_pinned_since_pipeworx_changed_it() -> None:
    (fred,) = [
        specification
        for _, specification in tool_steps()
        if specification.requirement.name == "pipeworx_fred_get_series"
    ]

    assert fred.requirement.version == "1.0.1"


def test_every_pipeworx_answer_is_divided_by_segment_json_for_citing() -> None:
    drafter, _ = prompt("draft")

    for source in SOURCES:
        divided = producer(drafter, source)
        specification = divided.specification

        assert isinstance(specification, ToolStepSpecification)
        assert (specification.requirement.name, specification.requirement.version) == (
            "segment_json",
            "1.1.0",
        )
        assert [(output.name, output.path) for output in divided.outputs] == [
            (source, ("extraction",))
        ]

        fetched = producer(divided, "source").specification

        assert isinstance(fetched, ToolStepSpecification)
        assert fetched.requirement.name in PIPEWORX


# Who drafts, and who judges


def test_the_drafter_and_the_judge_are_pinned_to_models_of_different_families() -> None:
    _, drafter = prompt("draft")
    _, judge = prompt("judge")

    assert drafter.model_selection == FixedModelSelection(
        provider="openrouter", model="anthropic/claude-haiku-5.5"
    )
    assert judge.model_selection == FixedModelSelection(
        provider="openrouter", model="google/gemini-4-argon"
    )


def test_every_citation_the_drafter_makes_is_checked_and_kept_whatever_it_finds() -> None:
    _, drafter = prompt("draft")

    assert drafter.citations == CitationPolicy(on_unverified="keep")
    assert drafter.output_format.value == "json"


def test_the_drafter_and_the_judge_see_the_same_request_and_five_sources() -> None:
    drafter_step, drafter = prompt("draft")
    judge_step, judge = prompt("judge")

    for step, specification in ((drafter_step, drafter), (judge_step, judge)):
        bound = {binding.variable_name for binding in specification.template.bindings}

        assert {"company", "question", *SOURCES} <= bound

        for source in ("company", "question", *SOURCES):
            assert f"{{{source}}}" in specification.template.text
            assert producer(step, source).id == producer(drafter_step, source).id


def test_the_judge_reads_the_checked_draft_and_writes_only_verdicts() -> None:
    judge_step, judge = prompt("judge")
    drafter_step, _ = prompt("draft")

    assert judge.citations is None
    assert producer(judge_step, "draft").id == drafter_step.id
    assert [(output.name, output.path) for output in judge_step.outputs] == [
        ("verdicts", ("verdicts",))
    ]
    assert '"verdict": "supported"' in judge.template.text
    assert "A verified quote is not enough" in judge.template.text


def test_the_judge_lines_up_sources_a_claim_joins_and_takes_null_as_missing() -> None:
    _, judge = prompt("judge")
    text = " ".join(judge.template.text.split())

    assert "A claim that draws on two sources is supported only if each part is" in text
    assert "a fiscal year ending in September is not a calendar year or a single month" in text
    assert "A value of null is missing" in text
    assert "a figure worked out from its sources rather than stated in them" in text


def test_the_judge_finds_unsupported_any_claim_with_a_citation_that_did_not_verify() -> None:
    _, judge = prompt("judge")
    text = " ".join(judge.template.text.split())

    assert (
        "A claim with any citation that did not verify is unsupported, whatever the segments "
        "say: name that citation in your reason." in text
    )


def test_the_judge_asks_whose_figure_a_claim_sets_beside_the_companys() -> None:
    _, judge = prompt("judge")
    text = " ".join(judge.template.text.split())

    assert (
        "A claim that sets a figure beside the company's own figures, compares the two, or "
        "calls the figure the company's, says the figure is the company's." in text
    )
    assert "shows, by name, that the company is its subject, its filer or its recipient" in text
    assert "A record whose own entries name other companies does not show that" in text
    assert "A claim that only reports what a source says, and names the source" in text
    assert "Read the whole draft before you give any verdict" in text


def test_the_judge_is_version_1_1_1_and_the_drafter_1_1_0() -> None:
    assert prompt("judge")[1].metadata.version == "1.1.1"
    assert prompt("draft")[1].metadata.version == "1.1.0"


def test_the_drafter_answers_the_question_and_leaves_out_what_it_cannot_cite() -> None:
    _, drafter = prompt("draft")
    text = " ".join(drafter.template.text.split())

    assert "The question: {question}" in text
    assert "A claim may draw on more than one source, and cites each" in text
    assert "Leave out anything you cannot cite, even if the question asks for it" in text


def test_publish_brief_has_the_last_word_and_its_output_is_the_result() -> None:
    final = workflow().steps[-1]
    specification = final.specification

    assert isinstance(specification, ToolStepSpecification)
    assert specification.requirement.name == "publish_brief"
    assert producer(final, "draft").id == prompt("draft")[0].id
    assert producer(final, "verdicts").id == prompt("judge")[0].id
    result = workflow().result

    assert result is not None
    assert result.name == "briefing"


# What a run may spend


def test_no_step_retries_loops_or_maps() -> None:
    for step in workflow().steps:
        assert step.retry_policy.max_attempts == 1, step.id

    called = {specification.requirement.name for _, specification in tool_steps()}

    assert not called & {"loop_workflow", "map_workflow", "run_workflow"}


def test_a_run_makes_five_pipeworx_calls_and_two_model_calls() -> None:
    called = [specification.requirement.name for _, specification in tool_steps()]
    prompts = [
        step
        for step in workflow().steps
        if isinstance(step.specification, ContextPromptStrategySpec)
    ]

    assert sum(name in PIPEWORX for name in called) == 5
    assert len(prompts) == 2


def test_it_declares_that_it_reads_and_spends_and_takes_only_public_data() -> None:
    declared = trust()

    assert declared["tier"] == "official"
    assert declared["side_effects"] == ["read", "spend"]
    assert declared["data_labels"] == ["public"]


# Its keys


KEY_LIKE: Final = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|Bearer\s+\S{8,}|pwx_[A-Za-z0-9]{8,})")


def test_its_example_names_both_keys_and_holds_neither() -> None:
    example = (FOLDER / ".env.example").read_text(encoding="utf-8")
    assigned = dict(
        line.split("=", 1) for line in example.splitlines() if line and not line.startswith("#")
    )

    assert assigned == {"PIPEWORX_API_KEY": "", "OPENROUTER_API_KEY": ""}


def kept(
    path: Path,
) -> bool:
    """Return whether git keeps a file: a local .env, which it ignores, holds real keys."""

    return path.is_file() and not (path.name.startswith(".env") and path.name != ".env.example")


def test_no_file_git_keeps_in_its_folder_holds_anything_like_a_key() -> None:
    for path in FOLDER.rglob("*"):
        if kept(path):
            assert KEY_LIKE.search(path.read_text(encoding="utf-8")) is None, path


def test_git_ignores_a_real_env_file_and_keeps_the_example() -> None:
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert ".env" in ignored
    assert ".env.*" in ignored
    assert "!.env.example" in ignored


# Its README


def readme() -> str:
    """Return what the workflow's README says."""

    return (FOLDER / "README.md").read_text(encoding="utf-8")


def example() -> dict[str, Any]:
    """Return the result of the run its README shows."""

    found: dict[str, Any] = json.loads(
        (FOLDER / "examples" / "msft-contracts.json").read_text(encoding="utf-8")
    )

    return found


def test_its_readme_names_the_models_and_the_tools_it_pins() -> None:
    _, drafter = prompt("draft")
    _, judge = prompt("judge")

    for model in (drafter.model_selection, judge.model_selection):
        assert isinstance(model, FixedModelSelection)
        assert f"`{model.identifier}`" in readme()

    for _, specification in tool_steps():
        assert f"`{specification.requirement.name}`" in readme()


def test_its_readme_runs_the_workflow_it_documents_on_public_input() -> None:
    command = f'azathoth workflow run {workflow().metadata.id} --input \'{{"company": "AAPL", '
    said = " ".join(readme().split())

    assert command in readme()
    assert "--sensitivity public" in said
    assert "azathoth workflow import workflows/miskatonic/workflow.json" in readme()


def test_its_readme_asks_for_a_credit_limit_and_names_both_keys() -> None:
    assert "credit limit" in readme()
    assert "$5" in readme()
    assert "`PIPEWORX_API_KEY`" in readme()
    assert "`OPENROUTER_API_KEY`" in readme()


def test_its_readme_shows_the_brief_its_example_run_published() -> None:
    run = example()
    value = run["value"]

    assert f"Run `{run['run_id']}`" in readme()
    assert f"```markdown\n{value['brief']}```\n" in readme()


def test_its_example_published_and_rejected_what_it_counts() -> None:
    value = example()["value"]
    counts = value["counts"]

    assert counts["published"] == len(value["published"])
    assert counts["rejected"] == len(value["rejected"])
    assert counts["claims"] == counts["published"] + counts["rejected"]


def test_its_readme_shows_the_claim_its_example_run_rejected_and_why() -> None:
    (rejected,) = example()["value"]["rejected"]
    quoted = " ".join(
        line.removeprefix("> ") for line in readme().splitlines() if line.startswith("> ")
    )

    assert rejected["by"] == "judge"
    assert rejected["text"] in quoted
    assert rejected["reason"].removeprefix("unsupported: ") in quoted


def test_its_readme_shows_the_digests_of_the_fred_change_it_refused() -> None:
    listed = json.loads((FIXTURES / "cpi.listed.json").read_text(encoding="utf-8"))
    served = mcp_schema_digest(listed["input_schema"], listed["output_schema"])
    said = " ".join(readme().split())

    pinned = "eee4253227c9caf9f2b7b10552d66f3f88caba9ce8d0870c19e1bbd49b032861"

    assert f"pinned {pinned}, served {served}." in said


def test_its_readme_points_to_the_judges_benchmark() -> None:
    assert "[miskatonic-judge](../miskatonic-judge/README.md)" in readme()
    assert "three executions in a row pass all 14" in " ".join(readme().split())


def test_its_readme_says_receipts_and_claims_nothing_more() -> None:
    said = readme().lower()

    for word in ("immutable", "tamper-proof", "compliant", "compliance"):
        assert word not in said, word

    assert said.count("tamper-evident") == said.count("not tamper-evident")
