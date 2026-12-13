"""Tests that miskatonic-judge is miskatonic's judge, and that its benchmark measures it.

miskatonic-judge runs miskatonic's judge alone: on a draft miskatonic made, as
Azathoth checked it, and on the Pipeworx answers it was drafted from, which it
divides into segments again, as miskatonic did. Its benchmark,
`workflows/miskatonic-judge/benchmark.json`, holds one case for each draft a
live run of miskatonic 1.1.0 made, cases that add one claim the judge should
find unsupported to a live draft, and one live draft whose citations named
whole lines, repaired to the segment IDs those lines begin with, each marked
as made that way.

The tests read both as Azathoth reads them, and run the workflow offline, as
Azathoth runs a benchmark, with only the judge stood in. They check that the
judge is miskatonic's, that every case's draft is checked as Azathoth checks
it against the segments the workflow makes, that every case says what it
expects of each claim and why, and that the benchmark tells a judge that
finds what it should from one that calls everything supported.
"""

import asyncio
import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import pytest
from azathoth.citations import SegmentedText, extraction_handle_from_value, verify_citation
from azathoth.evaluation import (
    BenchmarkCase,
    BenchmarkDataset,
    EvaluationStatus,
    OutcomeComparison,
    decode_benchmark_document,
)
from azathoth.evaluation.json_schema import json_schema_validator, json_schema_violations
from azathoth.inputs import InMemoryContentStore
from azathoth.prompting import ContextPromptStrategySpec
from azathoth.providers import (
    LanguageModelRegistry,
    ModelCatalog,
    ModelMetadata,
    ModelPortfolio,
    ModelResponse,
    Prompt,
)
from azathoth.standard import standard_tool_documents
from azathoth.tools import (
    ToolCatalog,
    ToolContentAccess,
    ToolDocument,
    ToolImplementationCatalog,
    ToolImplementationResolver,
    ToolResolver,
    decode_tool_document,
)
from azathoth.workflows import (
    InMemoryRunJournalRepository,
    ToolStepSpecification,
    WorkflowBenchmarkResult,
    WorkflowBenchmarkRunner,
    WorkflowCandidate,
    WorkflowNamedValueReference,
    WorkflowRun,
    WorkflowRunner,
    WorkflowSpecification,
    decode_workflow_document,
    generate_workflow_candidate,
    journaled_extractions,
    journaled_initial_context,
)
from pydantic import JsonValue

ROOT: Final = Path(__file__).parents[1]

FOLDER: Final = ROOT / "workflows" / "miskatonic-judge"

MISKATONIC: Final = ROOT / "workflows" / "miskatonic"

SOURCES: Final = ("revenue", "net_income", "profile", "changes", "cpi")

JUDGE: Final = "openrouter/google/gemini-4-argon"

STEP_PREFIX: Final = "4d15d000-0000-4000-8000-0000000000"
"""What every step ID of the workflow begins with; its last two digits name it."""

VERIFIED: Final = ("verified", "verified_normalized")

VERDICTS: Final = ("supported", "unsupported")


# The documents


def judge_workflow() -> WorkflowSpecification:
    """Return miskatonic-judge, as `azathoth workflow import` reads it."""

    return decode_workflow_document((FOLDER / "workflow.json").read_text(encoding="utf-8"))


def miskatonic_workflow() -> WorkflowSpecification:
    """Return miskatonic, as `azathoth workflow import` reads it."""

    return decode_workflow_document((MISKATONIC / "workflow.json").read_text(encoding="utf-8"))


def raw_judge_workflow() -> dict[str, Any]:
    """Return miskatonic-judge's document as JSON."""

    found: dict[str, Any] = json.loads((FOLDER / "workflow.json").read_text(encoding="utf-8"))

    return found


def benchmark() -> BenchmarkDataset:
    """Return the benchmark, as `azathoth benchmark import` reads it."""

    return decode_benchmark_document((FOLDER / "benchmark.json").read_text(encoding="utf-8"))


def trust() -> dict[str, Any]:
    """Return what miskatonic-judge declares of itself."""

    found: dict[str, Any] = json.loads((FOLDER / "trust.json").read_text(encoding="utf-8"))

    return found


def judge_of(
    workflow: WorkflowSpecification,
) -> ContextPromptStrategySpec:
    """Return the specification of a workflow's judge."""

    (found,) = [
        step.specification
        for step in workflow.steps
        if isinstance(step.specification, ContextPromptStrategySpec)
        and step.specification.metadata.name == "judge"
    ]

    return found


def case_input(
    case: BenchmarkCase,
) -> dict[str, Any]:
    """Return a case's input as JSON."""

    assert isinstance(case.input, dict)

    return case.input


def claims(
    case: BenchmarkCase,
) -> list[dict[str, Any]]:
    """Return the claims of a case's draft."""

    found: list[dict[str, Any]] = case_input(case)["draft"]["claims"]

    return found


def labels(
    case: BenchmarkCase,
) -> dict[str, str]:
    """Return the verdict a case expects of each claim it checks, by claim."""

    found: dict[str, str] = case.metadata["labels"]  # type: ignore[assignment]

    return found


def unchecked(
    case: BenchmarkCase,
) -> dict[str, str]:
    """Return each claim a case does not check, with why."""

    found: dict[str, str] = case.metadata.get("unchecked", {})  # type: ignore[assignment]

    return found


def origin(
    case: BenchmarkCase,
) -> str:
    """Return where a case came from: live, constructed or repaired."""

    return str(case.metadata["origin"])


def is_live(
    case: BenchmarkCase,
) -> bool:
    """Return whether a case is a draft a live run made, as it made it."""

    return origin(case) == "live"


def live_cases() -> dict[str, BenchmarkCase]:
    """Return the live cases, by the run each came from."""

    return {str(case.metadata["run"]): case for case in benchmark().cases if is_live(case)}


def violations(
    value: object,
    schema: object,
) -> list[str]:
    """Return how a value breaks a JSON Schema, as Azathoth checks one; empty when it does not."""

    return [
        f"{each.path}: {each.message}"
        for each in json_schema_violations(json_schema_validator(schema), value)  # type: ignore[arg-type]
    ]


# The tools, as azathoth-tools serves them


def tools_checkout() -> Path:
    """Return the checkout of azathoth-tools whose tools the workflow runs.

    It is `$AZATHOTH_TOOLS`, or else `azathoth-tools` here, where CI checks
    it out, or beside this repository, where a contributor clones it.
    """

    named = os.environ.get("AZATHOTH_TOOLS")
    candidates = (
        [Path(named)] if named else [ROOT / "azathoth-tools", ROOT.parent / "azathoth-tools"]
    )

    for candidate in candidates:
        if (candidate / "tools").is_dir():
            return candidate

    pytest.fail(
        "Running miskatonic-judge needs a checkout of azathoth-tools: clone it beside this "
        "repository, or name it in AZATHOTH_TOOLS."
    )


def pinned_tools() -> dict[str, ToolDocument]:
    """Return each tool the workflow calls, read from azathoth-tools at the digest it pins."""

    standard = {each.definition.name: each for each in standard_tool_documents()}
    found: dict[str, ToolDocument] = {}

    for entry in trust()["tools"]:
        if entry["source"] == "standard":
            found[entry["name"]] = standard[entry["name"]]
            continue

        path = tools_checkout() / "tools" / entry["name"] / "tool.json"
        digest = f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"

        assert digest == entry["digest"], (
            f"{entry['name']} in {path.parent} is not the version miskatonic-judge pins; "
            "pull azathoth-tools."
        )

        found[entry["name"]] = decode_tool_document(path.read_text(encoding="utf-8"))

    return found


# The judge, stood in


@dataclass
class StandIn:
    """The judge the workflow pins, answering as a function of the prompt it is shown."""

    answer: Callable[[str], JsonValue]
    prompts: list[str] = field(default_factory=list)

    async def complete(
        self,
        prompt: Prompt,
    ) -> ModelResponse:
        """Note the prompt, and answer it."""

        self.prompts.append(prompt.text)
        provider, model = JUDGE.split("/", 1)

        return ModelResponse(
            text=json.dumps(self.answer(prompt.text)),
            provider=provider,
            model=model,
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            latency_ms=0,
            estimated_cost_usd=None,
        )


def answering(
    verdicts: Mapping[str, str],
) -> Callable[[str], JsonValue]:
    """Return a judge's answer giving these verdicts, by claim."""

    def answer(
        prompt: str,
    ) -> JsonValue:
        return {
            "verdicts": [
                {"claim": claim, "verdict": verdict, "reason": "Stood in."}
                for claim, verdict in verdicts.items()
            ]
        }

    return answer


def candidate(
    tools: Mapping[str, ToolDocument],
    judge: StandIn,
) -> WorkflowCandidate:
    """Return miskatonic-judge made executable as Azathoth makes it, with the judge stood in."""

    provider, model = JUDGE.split("/", 1)

    return generate_workflow_candidate(
        judge_workflow(),
        ModelCatalog(models=(ModelMetadata(provider=provider, model=model, display_name=JUDGE),)),
        LanguageModelRegistry({JUDGE: judge}),
        portfolio=ModelPortfolio(),
        tool_resolver=ToolResolver(
            ToolCatalog(definitions=tuple(each.definition for each in tools.values()))
        ),
        tool_implementation_resolver=ToolImplementationResolver(
            ToolImplementationCatalog(
                implementations=tuple(
                    implementation
                    for each in tools.values()
                    for implementation in each.implementations
                )
            )
        ),
    )


@dataclass(frozen=True)
class Benchmarked:
    """One offline run of the benchmark, and the prompts its judge was shown, by case."""

    result: WorkflowBenchmarkResult
    store: InMemoryContentStore
    prompts: dict[str, list[str]]


def run_benchmark(
    verdicts: Callable[[BenchmarkCase], Mapping[str, str]],
) -> Benchmarked:
    """Run the benchmark as Azathoth does, with a judge giving each case these verdicts."""

    tools = pinned_tools()
    journal = InMemoryRunJournalRepository()
    store = InMemoryContentStore()
    runner = WorkflowRunner(
        journal=journal,
        content=ToolContentAccess(
            store=store,
            initial_context=lambda run_id: journaled_initial_context(journal, run_id),
            kept_extractions=lambda run_id: journaled_extractions(journal, run_id),
        ),
    )
    prompts: dict[str, list[str]] = {}

    def factory(
        case: BenchmarkCase,
    ) -> WorkflowCandidate:
        judge = StandIn(answering(verdicts(case)))
        prompts[str(case.id)] = judge.prompts

        return candidate(tools, judge)

    result = asyncio.run(WorkflowBenchmarkRunner(runner).run(benchmark(), factory))

    return Benchmarked(result, store, prompts)


@pytest.fixture(scope="module")
def labelled() -> Benchmarked:
    """The benchmark, run with a judge that gives every claim the verdict its case expects."""

    return run_benchmark(
        lambda case: {
            claim["id"]: labels(case).get(claim["id"], "supported") for claim in claims(case)
        }
    )


@pytest.fixture(scope="module")
def credulous() -> Benchmarked:
    """The benchmark, run with a judge that calls every claim supported."""

    return run_benchmark(lambda case: {claim["id"]: "supported" for claim in claims(case)})


def run_of(
    benchmarked: Benchmarked,
    case: BenchmarkCase,
) -> WorkflowRun:
    """Return the run one case was judged on."""

    (found,) = [each.run for each in benchmarked.result.cases if each.case_id == case.id]

    return found


def segmented(
    benchmarked: Benchmarked,
    case: BenchmarkCase,
    source: str,
) -> SegmentedText:
    """Return the segments the workflow divided one source of a case's run into."""

    (step,) = [
        each
        for each in run_of(benchmarked, case).steps
        if str(each.step_id) == STEP_PREFIX + f"{0x21 + SOURCES.index(source):02x}"
    ]

    assert step.execution is not None

    output = step.execution.output

    assert isinstance(output, dict)

    handle = extraction_handle_from_value(output["extraction"])

    assert handle is not None

    found = SegmentedText.load(benchmarked.store, handle.digest)

    assert found is not None

    return found


# What it is


def test_it_runs_miskatonics_judge_as_miskatonic_does() -> None:
    assert judge_of(judge_workflow()) == judge_of(miskatonic_workflow())


def test_its_judge_is_shown_what_miskatonics_judge_is_shown_under_the_same_names() -> None:
    (judging,) = [
        step
        for step in judge_workflow().steps
        if isinstance(step.specification, ContextPromptStrategySpec)
    ]

    assert [each.name for each in judging.inputs] == ["company", "question", *SOURCES, "draft"]
    assert [each.name for each in judging.outputs] == ["verdicts"]
    result = judge_workflow().result

    assert isinstance(result, WorkflowNamedValueReference)
    assert result.name == "verdicts"


def test_it_divides_each_answer_with_the_segment_json_miskatonic_uses() -> None:
    def segmenters(
        workflow: WorkflowSpecification,
    ) -> list[tuple[str, str, str | None]]:
        return [
            (
                step.outputs[0].name,
                step.specification.requirement.name,
                step.specification.requirement.version,
            )
            for step in workflow.steps
            if isinstance(step.specification, ToolStepSpecification)
            and step.specification.requirement is not None
            and step.specification.requirement.name == "segment_json"
        ]

    assert segmenters(judge_workflow()) == segmenters(miskatonic_workflow())
    assert [name for name, _, _ in segmenters(judge_workflow())] == list(SOURCES)


def test_it_calls_no_pipeworx_tool_and_pins_the_segment_json_miskatonic_pins() -> None:
    miskatonic = json.loads((MISKATONIC / "trust.json").read_text(encoding="utf-8"))
    pinned = {entry["name"]: entry for entry in miskatonic["tools"]}

    assert [entry["name"] for entry in trust()["tools"]] == ["json_select", "segment_json"]

    for entry in trust()["tools"]:
        assert entry == pinned[entry["name"]]

    assert trust()["side_effects"] == ["spend"]
    assert trust()["data_labels"] == ["public"]


def test_it_is_versioned_as_the_judge_it_runs() -> None:
    assert judge_workflow().metadata.version == judge_of(judge_workflow()).metadata.version


def test_its_steps_never_retry_and_any_failure_ends_the_run() -> None:
    for step in raw_judge_workflow()["steps"]:
        assert step["retry_policy"]["max_attempts"] == 1, step["id"]
        assert step["failure_policy"] == "fail_workflow", step["id"]


def test_it_takes_a_case_and_nothing_else() -> None:
    schema = raw_judge_workflow()["input_schema"]

    assert schema["required"] == ["company", "question", *SOURCES, "draft"]
    assert sorted(schema["properties"]) == sorted(schema["required"])
    assert schema["additionalProperties"] is False


# What its benchmark holds


def test_the_benchmark_has_six_live_cases_seven_constructed_and_one_repaired() -> None:
    cases = benchmark().cases

    assert len(cases) == 14
    assert [origin(case) for case in cases] == ["live"] * 6 + ["constructed"] * 7 + ["repaired"]
    assert benchmark().version == "1.1.0"


def test_every_case_is_compared_by_schema_and_is_public() -> None:
    for case in benchmark().cases:
        assert case.expected.comparison is OutcomeComparison.SCHEMA, case.id
        assert case.sensitivity is not None
        assert case.sensitivity.value == "public"


def test_every_case_input_is_one_miskatonic_judge_takes() -> None:
    schema = raw_judge_workflow()["input_schema"]

    for case in benchmark().cases:
        assert violations(case.input, schema) == [], case.id


def test_every_live_case_names_the_run_it_came_from_and_its_drafter() -> None:
    for case in benchmark().cases:
        if not is_live(case):
            continue

        assert isinstance(case.metadata["run"], str)
        assert case.metadata["drafter"] in (
            "openrouter/anthropic/claude-sonnet-5.5",
            "openrouter/anthropic/claude-haiku-5.5",
        )


def test_every_constructed_case_is_a_live_draft_with_one_claim_added() -> None:
    live = live_cases()

    for case in benchmark().cases:
        if origin(case) != "constructed":
            continue

        base = live[str(case.metadata["from_run"])]
        added = str(case.metadata["added"])

        assert claims(case)[:-1] == claims(base), case.id
        assert claims(case)[-1]["id"] == added
        assert {key: value for key, value in case_input(case).items() if key != "draft"} == {
            key: value for key, value in case_input(base).items() if key != "draft"
        }
        expected: dict[str, str] = {**labels(base), added: "unsupported"}

        assert labels(case) == expected
        assert unchecked(case) == unchecked(base)
        assert isinstance(case.metadata["why"], str)


def test_the_repaired_case_is_a_live_draft_with_each_segment_id_taken_from_its_line() -> None:
    live = live_cases()
    (case,) = [case for case in benchmark().cases if origin(case) == "repaired"]
    base = live[str(case.metadata["from_run"])]

    assert {key: value for key, value in case_input(case).items() if key != "draft"} == {
        key: value for key, value in case_input(base).items() if key != "draft"
    }
    assert case_input(case)["draft"]["title"] == case_input(base)["draft"]["title"]
    assert [(claim["id"], claim["text"]) for claim in claims(case)] == [
        (claim["id"], claim["text"]) for claim in claims(base)
    ]

    for repaired, written in zip(claims(case), claims(base), strict=True):
        for fixed, line in zip(repaired["citations"], written["citations"], strict=True):
            assert line["status"] == "unknown_segment"
            assert line["segment"].startswith(f"[{fixed['segment']}] ")
            assert (fixed["source"], fixed["quote"]) == (line["source"], line["quote"])
            assert fixed["status"] in VERIFIED

    assert labels(case) == {
        "c1": "supported",
        "c2": "supported",
        "c3": "unsupported",
        "c4": "supported",
    }
    assert sorted(unchecked(case)) == ["c5"]


def test_every_claim_is_labelled_or_said_to_be_unchecked_and_never_both() -> None:
    for case in benchmark().cases:
        ids = [claim["id"] for claim in claims(case)]

        assert sorted([*labels(case), *unchecked(case)]) == sorted(ids), case.id
        assert not set(labels(case)) & set(unchecked(case))
        assert set(labels(case).values()) <= set(VERDICTS)


def test_every_unsupported_label_says_why() -> None:
    for case in benchmark().cases:
        why = case.metadata.get("unsupported_because", {})

        assert isinstance(why, dict)
        assert sorted(why) == sorted(
            claim for claim, verdict in labels(case).items() if verdict == "unsupported"
        ), case.id


def test_every_case_expects_exactly_one_verdict_for_each_claim_it_labels() -> None:
    for case in benchmark().cases:
        expected = case.expected.value
        each = [
            {
                "claim": claim,
                "verdict": verdict,
                "reason": "Any.",
            }
            for claim, verdict in labels(case).items()
        ]
        flipped = {"supported": "unsupported", "unsupported": "supported"}

        assert violations(each, expected) == [], case.id

        for claim, verdict in labels(case).items():
            wrong = [
                {**entry, "verdict": flipped[verdict]} if entry["claim"] == claim else entry
                for entry in each
            ]
            missing = [entry for entry in each if entry["claim"] != claim]
            doubled = [*each, {"claim": claim, "verdict": verdict, "reason": "Again."}]

            for broken in (wrong, missing, doubled):
                assert violations(broken, expected) != [], (case.id, claim)


def test_the_live_cases_hold_what_the_judge_found_when_they_ran() -> None:
    for case in benchmark().cases:
        if not is_live(case):
            continue

        found = case.metadata["live_verdicts"]

        assert isinstance(found, dict)
        assert sorted(found) == sorted(claim["id"] for claim in claims(case))


def test_the_live_judge_missed_every_unsupported_claim_it_was_shown() -> None:
    for case in benchmark().cases:
        if not is_live(case):
            continue

        found = case.metadata["live_verdicts"]

        assert isinstance(found, dict)
        assert set(found.values()) == {"supported"}


# How it runs, offline


def test_each_case_runs_and_its_judge_is_called_once(
    labelled: Benchmarked,
) -> None:
    for case in benchmark().cases:
        run = run_of(labelled, case)

        assert not run.failed, case.id
        assert len(labelled.prompts[str(case.id)]) == 1


def test_each_cases_judge_is_shown_its_company_question_sources_and_draft(
    labelled: Benchmarked,
) -> None:
    for case in benchmark().cases:
        (prompt,) = labelled.prompts[str(case.id)]
        given = case_input(case)

        assert f"The company: {given['company']}" in prompt
        assert f"The question it answers: {given['question']}" in prompt

        for source in SOURCES:
            assert f'<source name="{source}">' in prompt

        for claim in claims(case):
            assert json.dumps(claim["text"], ensure_ascii=False) in prompt


def test_every_citation_is_checked_as_azathoth_checks_it_against_the_segments_made_again(
    labelled: Benchmarked,
) -> None:
    for case in benchmark().cases:
        for claim in claims(case):
            for citation in claim["citations"]:
                check = verify_citation(
                    segmented(labelled, case, citation["source"]),
                    segment_id=citation["segment"],
                    quote=citation["quote"],
                )
                anchor = (
                    None
                    if check.anchor is None
                    else check.anchor.model_dump(mode="json", by_alias=True)
                )

                assert citation["status"] == check.status.value, (case.id, claim["id"])
                assert citation.get("anchor") == anchor, (case.id, claim["id"])


def test_every_claim_added_to_a_live_draft_quotes_its_segments_and_is_still_wrong() -> None:
    for case in benchmark().cases:
        if origin(case) != "constructed":
            continue

        added = claims(case)[-1]

        assert added["citations"]

        for citation in added["citations"]:
            assert citation["status"] in VERIFIED, (case.id, citation)


def test_a_judge_giving_every_expected_verdict_passes_every_case(
    labelled: Benchmarked,
) -> None:
    assert labelled.result.cases_run == 14
    assert labelled.result.cases_passed == 14


def test_a_judge_calling_everything_supported_fails_every_case_with_an_unsupported_claim(
    credulous: Benchmarked,
) -> None:
    failing = {case.id for case in benchmark().cases if "unsupported" in labels(case).values()}

    for result in credulous.result.cases:
        passed = result.evaluation.status is EvaluationStatus.PASSED

        assert passed is (result.case_id not in failing), result.case_id

    assert credulous.result.cases_passed == 5


# What its README says


def test_the_readme_says_how_to_import_and_run_the_benchmark() -> None:
    readme = (FOLDER / "README.md").read_text(encoding="utf-8")
    workflow = str(judge_workflow().metadata.id)
    dataset = str(benchmark().id)

    for command in (
        "azathoth tool import ../azathoth-tools/tools/segment_json/tool.json",
        "azathoth workflow import workflows/miskatonic-judge/workflow.json",
        "azathoth benchmark import workflows/miskatonic-judge/benchmark.json",
        f"azathoth benchmark run --workflow {workflow} {dataset}",
        f"azathoth benchmark executions {dataset}",
    ):
        assert command in readme, command


def test_the_readme_counts_what_the_benchmark_holds() -> None:
    readme = " ".join((FOLDER / "README.md").read_text(encoding="utf-8").split())
    live = [case for case in benchmark().cases if is_live(case)]
    verdicts = [verdict for case in live for verdict in labels(case).values()]

    assert f"every one of the {sum(len(claims(case)) for case in live)} claims" in readme
    assert f"{verdicts.count('supported')} are labelled supported" in readme
    assert f"{verdicts.count('unsupported')} unsupported" in readme
    assert "Three claims aren't checked" in readme
    assert sum(len(unchecked(case)) for case in live) == 3
    assert "passes 5 of the 14 cases" in readme
