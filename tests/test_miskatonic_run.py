"""Tests that run miskatonic end to end, offline, as Azathoth runs it.

The workflow document is the one in `workflows/miskatonic/`, made executable
by Azathoth's own candidate generation, from the tools azathoth-tools serves
at the digests its trust pins and the standard tools of the Azathoth installed
here. Two things are stood in, and nothing else:

- Pipeworx. A replay server for each of its packs, the catalog and FRED,
  lists its tools under the schemas Pipeworx lists them under, and answers
  each call with what Pipeworx answered when it was called live
  (`tests/fixtures/miskatonic/`), and only when it is called with the same
  arguments. Azathoth's own MCP executor calls them, with a test key.
- The two models. The drafter answers with a fixed draft, citing segments it
  finds in the prompt Azathoth rendered for it; the judge answers with fixed
  verdicts. Each is registered under the model the workflow pins.

Azathoth divides each answer, keeps its bytes, checks every citation the
draft makes, and publish_brief decides what is published, all as they would
in a live run.
"""

import asyncio
import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final

import mcp_types as types
import pytest
from azathoth.context import Context
from azathoth.execution import ExecutionResult
from azathoth.inputs import JSON_MEDIA_TYPE, InMemoryContentStore, ResolvedInput
from azathoth.prompting import CITATIONS_RESOURCE_KIND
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
    ProcessToolExecutor,
    RuntimeToolExecutor,
    ToolCatalog,
    ToolContentAccess,
    ToolDocument,
    ToolImplementationCatalog,
    ToolImplementationResolver,
    ToolResolver,
    ToolStrategy,
    decode_tool_document,
)
from azathoth.tools.mcp_document import MCP_TEXT_OUTPUT_SCHEMA
from azathoth.tools.mcp_execution import McpConnection, McpToolExecutor
from azathoth.workflows import (
    InMemoryRunJournalRepository,
    WorkflowCandidate,
    WorkflowRun,
    WorkflowRunner,
    WorkflowStepStatus,
    create_workflow_input_events,
    decode_workflow_document,
    generate_workflow_candidate,
    journaled_extractions,
    journaled_initial_context,
)
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from pydantic import JsonValue

ROOT: Final = Path(__file__).parents[1]

FOLDER: Final = ROOT / "workflows" / "miskatonic"

FIXTURES: Final = Path(__file__).parent / "fixtures" / "miskatonic"

SOURCES: Final = ("revenue", "net_income", "profile", "changes", "cpi")
"""What the workflow asks Pipeworx, by the name each answer is cited under."""

CATALOG: Final = "https://gateway.pipeworx.io/pipeworx-catalog/mcp"

FRED: Final = "https://gateway.pipeworx.io/fred/mcp"

PACKS: Final = {"cpi": FRED}
"""The pack each source is asked of, where it is not the catalog."""

KEY: Final = "PIPEWORX_API_KEY"

DRAFTER: Final = "openrouter/anthropic/claude-haiku-5.5"

JUDGE: Final = "openrouter/google/gemini-4-argon"

TICKER: Final = "AAPL"

QUESTION: Final = (
    "How did Apple do in fiscal 2026, how much federal contracting does it do, and how did "
    "US consumer prices move over its fiscal year?"
)

STEP_PREFIX: Final = "4d150000-0000-4000-8000-0000000000"
"""What every step ID of the workflow begins with; its last two digits name it."""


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
        "Running miskatonic needs a checkout of azathoth-tools: clone it beside this "
        "repository, or name it in AZATHOTH_TOOLS."
    )


def pinned_tools() -> dict[str, ToolDocument]:
    """Return each tool the workflow calls, read from azathoth-tools at the digest it pins.

    A tool whose definition is not the one the workflow's trust pins is
    refused, so the run is of the tools the workflow was reviewed with. A
    standard tool is the one the Azathoth installed here ships.
    """

    trust = json.loads((FOLDER / "trust.json").read_text(encoding="utf-8"))
    standard = {each.definition.name: each for each in standard_tool_documents()}
    found: dict[str, ToolDocument] = {}

    for entry in trust["tools"]:
        if entry["source"] == "standard":
            found[entry["name"]] = standard[entry["name"]]
            continue

        path = tools_checkout() / "tools" / entry["name"] / "tool.json"
        digest = f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"

        assert digest == entry["digest"], (
            f"{entry['name']} in {path.parent} is not the version miskatonic pins; "
            "pull azathoth-tools."
        )

        found[entry["name"]] = decode_tool_document(path.read_text(encoding="utf-8"))

    return found


# Pipeworx, replayed


def recorded(
    source: str,
) -> dict[str, Any]:
    """Return what Pipeworx answered, live, to the call a source comes from."""

    found: dict[str, Any] = json.loads((FIXTURES / f"{source}.json").read_text(encoding="utf-8"))

    return found


def listed_schemas(
    document: ToolDocument,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return a catalog tool's schemas as Pipeworx lists them: with no output schema."""

    definition = document.definition
    carried = dict(definition.output_schema.json_schema)

    return (
        dict(definition.input_schema.json_schema),
        None if carried == MCP_TEXT_OUTPUT_SCHEMA else carried,
    )


def catalog_listing(
    tools: Mapping[str, ToolDocument],
) -> dict[str, tuple[dict[str, Any], dict[str, Any] | None]]:
    """Return what Pipeworx's catalog pack lists, of the tools the workflow calls there."""

    return {
        document.implementations[0].mcp.tool: listed_schemas(document)
        for document in tools.values()
        if document.implementations[0].mcp is not None
        and document.implementations[0].mcp.server.url == CATALOG
    }


def fred_listing() -> dict[str, tuple[dict[str, Any], dict[str, Any] | None]]:
    """Return what Pipeworx's FRED pack lists for fred_get_series, its FRED key and all."""

    found = json.loads((FIXTURES / "cpi.listed.json").read_text(encoding="utf-8"))

    return {"fred_get_series": (found["input_schema"], found["output_schema"])}


def replay_server(
    listed: Mapping[str, tuple[dict[str, Any], dict[str, Any] | None]],
    calls: list[tuple[str, dict[str, Any]]],
) -> Server[Any]:
    """Return a server listing tools as one Pipeworx pack does, answering each recorded call.

    Every call is noted. A call with other arguments than one recorded is
    answered with an error, so the run fails rather than being answered for
    another call.
    """

    answers = [recorded(source) for source in SOURCES]

    async def list_tools(
        context: ServerRequestContext[Any],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=name,
                    description="Replayed.",
                    input_schema=input_schema,
                    output_schema=output_schema,
                )
                for name, (input_schema, output_schema) in listed.items()
            ]
        )

    async def call_tool(
        context: ServerRequestContext[Any],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        arguments = dict(params.arguments or {})
        calls.append((params.name, arguments))

        for answer in answers:
            if (answer["tool"], answer["arguments"]) == (params.name, arguments):
                result = answer["result"]

                return types.CallToolResult(
                    content=[
                        types.TextContent(type="text", text=block["text"])
                        for block in result["content"]
                    ],
                    structured_content=result["structured_content"],
                    is_error=result["is_error"],
                )

        return types.CallToolResult(
            content=[types.TextContent(type="text", text="Not a recorded call.")],
            is_error=True,
        )

    return Server("pipeworx-replay", on_list_tools=list_tools, on_call_tool=call_tool)


# The models, stood in


def segment_in(
    prompt: str,
    source: str,
    line: str,
) -> str:
    """Return the ID of the segment of one source a prompt shows as exactly this line."""

    section = prompt.split(f'<source name="{source}">', 1)[1].split("</source>", 1)[0]
    (found,) = [
        match.group(1)
        for match in re.finditer(rf"^\[(s\d+)\] {re.escape(line)}$", section, re.MULTILINE)
    ]

    return found


def billions(
    value: int,
) -> str:
    """Return dollars as a briefing writes them: $478.8 billion."""

    return f"${value / 1e9:.1f} billion"


def fact_value(
    source: str,
) -> int:
    """Return the figure Pipeworx answered for a company fact."""

    value: int = recorded(source)["result"]["structured_content"]["fact"]["value"]

    return value


def cpi_on(
    date: str,
) -> tuple[int, str | None]:
    """Return where FRED's answer holds the value for one month, and the value, or None."""

    observations = recorded("cpi")["result"]["structured_content"]["observations"]
    (found,) = [
        (index, each["value"]) for index, each in enumerate(observations) if each["date"] == date
    ]

    return found


def cpi_cited(
    date: str,
) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    """Return citations of one month's consumer price index: its date and its value."""

    index, value = cpi_on(date)

    return (
        ("cpi", f"observations[{index}].date: {date}", date),
        ("cpi", f"observations[{index}].value: {value}", str(value)),
    )


DRAFT: Final = (
    (
        "c1",
        f"Apple Inc. reported total revenue of {billions(fact_value('revenue'))} "
        "for its fiscal year ended September 26, 2026.",
        (
            ("revenue", "entity.name: Apple Inc.", "Apple Inc."),
            ("revenue", f"fact.value: {fact_value('revenue')}", str(fact_value("revenue"))),
            ("revenue", "fact.unit: USD", "USD"),
            ("revenue", "fact.period.end: 2026-09-26", "2026-09-26"),
        ),
    ),
    (
        "c2",
        f"Its net income for the same year was {billions(fact_value('net_income'))}.",
        (
            (
                "net_income",
                f"fact.value: {fact_value('net_income')}",
                str(fact_value("net_income")),
            ),
            ("net_income", "fact.unit: USD", "USD"),
            ("net_income", "fact.period.end: 2026-09-26", "2026-09-26"),
        ),
    ),
    (
        "c3",
        "Both figures come from its 10-K, accession 0000320193-26-000026.",
        (
            ("revenue", "fact.source.form: 10-K", "10-K"),
            ("revenue", "fact.source.accession: 0000320193-26-000026", "0000320193-26-000026"),
        ),
    ),
    (
        "c4",
        "Apple holds 3,715 federal contracts.",
        (("profile", "federal_contracts.count: 3715", "3715"),),
    ),
    (
        "c5",
        "Apple's revenue topped $500 billion.",
        (("revenue", f"fact.value: {fact_value('revenue')}", "500000000000"),),
    ),
    (
        "c6",
        "Its most recent SEC filing in the last 30 days was a Form 4, on December 3, 2026.",
        (
            ("changes", "new_filings[0].form: 4", "4"),
            ("changes", "new_filings[0].date: 2026-12-03", "2026-12-03"),
        ),
    ),
    (
        "c7",
        f"Its fiscal year ended in September 2026, when the US consumer price index stood at "
        f"{cpi_on('2026-09-01')[1]}, against {cpi_on('2025-09-01')[1]} in September 2025, on "
        "an index of 1982-1984=100.",
        (
            ("revenue", "fact.period.end: 2026-09-26", "2026-09-26"),
            *cpi_cited("2026-09-01"),
            *cpi_cited("2025-09-01"),
            ("cpi", "units: Index 1982-1984=100", "Index 1982-1984=100"),
        ),
    ),
    (
        "c8",
        "The US consumer price index stood at 324.8 in October 2025.",
        (
            ("cpi", f"observations[{cpi_on('2025-10-01')[0]}].date: 2025-10-01", "2025-10-01"),
            ("cpi", f"observations[{cpi_on('2025-10-01')[0]}].value: null", "324.8"),
        ),
    ),
)
"""What the drafter claims: each claim's ID, its text, and what it cites, as a
source, the line of the segment, and the quote. c4 quotes its source exactly,
but the contracts are other companies'; c5 quotes a figure its source does not
hold; c7 joins the filing and FRED's index, each cited; c8 quotes a value for
a month FRED has none for."""

PUBLISHED: Final = ("c1", "c2", "c3", "c6", "c7")

UNVERIFIED: Final = {"c5": [False], "c8": [True, False]}
"""Which citations of each claim Azathoth cannot verify, where it cannot verify one."""

CONTRACTS_REASON: Final = (
    "federal_contracts.recent names MAYER BROS. APPLE PRODUCTS INC., APPLETON MARINE INC "
    "and BIG APPLE SIGN CORP. as recipients, not Apple Inc."
)

VERDICTS: Final = {
    "verdicts": [
        {"claim": "c1", "verdict": "supported", "reason": "fact.value is Apple's revenue in USD."},
        {"claim": "c2", "verdict": "supported", "reason": "fact.value is its net income in USD."},
        {"claim": "c3", "verdict": "supported", "reason": "fact.source names the 10-K."},
        {"claim": "c4", "verdict": "unsupported", "reason": CONTRACTS_REASON},
        {"claim": "c5", "verdict": "unsupported", "reason": "fact.value is not 500000000000."},
        {"claim": "c6", "verdict": "supported", "reason": "new_filings[0] is a Form 4."},
        {
            "claim": "c7",
            "verdict": "supported",
            "reason": "fact.period.end is in September 2026, and cpi gives that month's index.",
        },
        {"claim": "c8", "verdict": "unsupported", "reason": "cpi has no value for 2025-10-01."},
    ]
}


@dataclass
class StandIn:
    """A model the workflow pins, answering as a function of the prompt it is shown."""

    identifier: str
    answer: Any
    prompts: list[str] = field(default_factory=list)

    async def complete(
        self,
        prompt: Prompt,
    ) -> ModelResponse:
        """Note the prompt, and answer it."""

        self.prompts.append(prompt.text)
        provider, model = self.identifier.split("/", 1)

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


def draft(
    prompt: str,
) -> dict[str, JsonValue]:
    """Return the draft, citing each segment by the ID the prompt shows it under."""

    return {
        "title": "Apple Inc., briefly",
        "claims": [
            {
                "id": claim,
                "text": text,
                "citations": [
                    {"source": source, "segment": segment_in(prompt, source, line), "quote": quote}
                    for source, line, quote in cited
                ],
            }
            for claim, text, cited in DRAFT
        ],
    }


# The run


@dataclass(frozen=True)
class Run:
    """One run of miskatonic, and everything it met."""

    run: WorkflowRun
    store: InMemoryContentStore
    calls: list[tuple[str, dict[str, Any]]]
    connections: list[McpConnection]
    drafter: StandIn
    judge: StandIn

    def execution(
        self,
        step: str,
    ) -> ExecutionResult:
        """Return what a step did, the step named by the last two digits of its ID."""

        (found,) = [each for each in self.run.steps if str(each.step_id) == STEP_PREFIX + step]

        assert found.execution is not None

        return found.execution

    def output(
        self,
        step: str,
    ) -> Any:
        """Return the output of a step, named by the last two digits of its ID."""

        return self.execution(step).output


def metadata(
    identifier: str,
) -> ModelMetadata:
    """Return a model the catalog lists, as `provider/vendor/model`."""

    provider, model = identifier.split("/", 1)

    return ModelMetadata(provider=provider, model=model, display_name=identifier)


def candidate(
    tools: Mapping[str, ToolDocument],
    registry: LanguageModelRegistry,
    executor: RuntimeToolExecutor,
) -> WorkflowCandidate:
    """Return the workflow made executable as Azathoth makes it, calling tools through executor.

    Candidate generation gives each tool step the executor every runtime
    has; the one given here differs only in where Pipeworx is.
    """

    generated = generate_workflow_candidate(
        decode_workflow_document((FOLDER / "workflow.json").read_text(encoding="utf-8")),
        ModelCatalog(models=tuple(metadata(identifier) for identifier in registry.identifiers)),
        registry,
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

    return replace(
        generated,
        steps=tuple(
            replace(
                step,
                strategy=ToolStrategy(
                    metadata=step.strategy.metadata,
                    implementation=step.strategy.implementation,
                    executor=executor,
                ),
            )
            if isinstance(step.strategy, ToolStrategy)
            else step
            for step in generated.steps
        ),
    )


@pytest.fixture(scope="module")
def miskatonic() -> Run:
    """Run miskatonic once for AAPL and a question, with Pipeworx replayed and models stood in."""

    tools = pinned_tools()
    calls: list[tuple[str, dict[str, Any]]] = []
    connections: list[McpConnection] = []
    servers = {
        CATALOG: replay_server(catalog_listing(tools), calls),
        FRED: replay_server(fred_listing(), calls),
    }

    def connect(
        connection: McpConnection,
    ) -> Server[Any]:
        connections.append(connection)

        return servers[str(connection.binding.server.url)]

    drafter = StandIn(DRAFTER, draft)
    judge = StandIn(JUDGE, lambda prompt: VERDICTS)
    executor = RuntimeToolExecutor(
        {
            "process": ProcessToolExecutor(),
            "mcp": McpToolExecutor(connect=connect, environ={KEY: "test-key"}),
        }
    )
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
    context = Context(
        events=create_workflow_input_events(
            ResolvedInput(
                value={"company": TICKER, "question": QUESTION}, media_type=JSON_MEDIA_TYPE
            ),
            producer="test",
        )
    )
    run = asyncio.run(
        runner.run_recording_failures(
            candidate(tools, LanguageModelRegistry({DRAFTER: drafter, JUDGE: judge}), executor),
            context,
        )
    )

    return Run(run, store, calls, connections, drafter, judge)


def briefing(
    miskatonic: Run,
) -> dict[str, Any]:
    """Return what publish_brief published, the workflow's result."""

    found: dict[str, Any] = miskatonic.output("41")

    return found


def bytes_sent(
    source: str,
) -> bytes:
    """Return the bytes a source was cited against: what Pipeworx sent for it.

    A tool answering with structured content gives the step that object, kept
    in its canonical JSON; one answering in text gives its text, kept as UTF-8.
    """

    result = recorded(source)["result"]
    structured = result["structured_content"]

    if structured is None:
        text: str = result["content"][0]["text"]

        return text.encode("utf-8")

    return json.dumps(structured, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


# What it calls


def test_every_step_runs_once_and_the_run_succeeds(
    miskatonic: Run,
) -> None:
    assert not miskatonic.run.failed

    for step in miskatonic.run.steps:
        assert step.status is WorkflowStepStatus.EXECUTED, step.step_id
        assert len(step.attempts) == 1, step.step_id


def test_it_calls_pipeworx_five_times_as_recorded_with_its_key(
    miskatonic: Run,
) -> None:
    assert sorted(miskatonic.calls, key=json.dumps) == sorted(
        [(recorded(source)["tool"], recorded(source)["arguments"]) for source in SOURCES],
        key=json.dumps,
    )
    assert sorted(str(each.binding.server.url) for each in miskatonic.connections) == sorted(
        PACKS.get(source, CATALOG) for source in SOURCES
    )

    for connection in miskatonic.connections:
        assert connection.headers.get("Authorization") == "Bearer test-key"


def test_it_never_gives_pipeworx_a_fred_key(
    miskatonic: Run,
) -> None:
    for _, arguments in miskatonic.calls:
        assert "_apiKey" not in arguments


def test_each_model_is_called_once_on_the_model_its_step_pins(
    miskatonic: Run,
) -> None:
    assert len(miskatonic.drafter.prompts) == 1
    assert len(miskatonic.judge.prompts) == 1

    for step, model in (("31", DRAFTER), ("32", JUDGE)):
        resources = miskatonic.execution(step).resources

        assert [each.identifier for each in resources if each.kind == "model"] == [model]


def test_the_drafter_and_the_judge_are_shown_every_source(
    miskatonic: Run,
) -> None:
    for prompt in (miskatonic.drafter.prompts[0], miskatonic.judge.prompts[0]):
        for source in SOURCES:
            assert f'<source name="{source}">' in prompt, source

        assert "entity.name: Apple Inc." in prompt
        assert "observations[2].value: 336.298" in prompt


def test_the_drafter_and_the_judge_are_given_the_company_and_the_question(
    miskatonic: Run,
) -> None:
    for prompt in (miskatonic.drafter.prompts[0], miskatonic.judge.prompts[0]):
        assert f"The company: {TICKER}" in prompt
        assert QUESTION in prompt


# What Azathoth checks


def test_azathoth_checks_every_citation_the_draft_makes(
    miskatonic: Run,
) -> None:
    checked = miskatonic.output("31")
    statuses = {
        claim["id"]: [citation["status"] for citation in claim["citations"]]
        for claim in checked["claims"]
    }

    assert statuses == {
        claim: [
            "verified" if verified else "quote_not_found"
            for verified in UNVERIFIED.get(claim, [True] * len(cited))
        ]
        for claim, _, cited in DRAFT
    }


def test_the_judge_reads_the_draft_azathoth_checked(
    miskatonic: Run,
) -> None:
    prompt = miskatonic.judge.prompts[0]

    assert '"status":"quote_not_found"' in prompt
    assert '"status":"verified"' in prompt


def test_azathoth_keeps_its_checks_of_the_draft(
    miskatonic: Run,
) -> None:
    (kept,) = [
        resource
        for resource in miskatonic.execution("31").resources
        if resource.kind == CITATIONS_RESOURCE_KIND
    ]
    cited = sum(len(each) for _, _, each in DRAFT)

    unverified = sum(each.count(False) for each in UNVERIFIED.values())

    assert kept.attributes == {
        "citations": cited,
        "verified": cited - unverified,
        "verified_normalized": 0,
        "quote_not_found": unverified,
        "unknown_segment": 0,
    }
    assert miskatonic.store.contains(kept.identifier)


# What it publishes


def test_only_claims_both_the_citations_and_the_judge_support_are_published(
    miskatonic: Run,
) -> None:
    published = briefing(miskatonic)

    assert [claim["id"] for claim in published["published"]] == list(PUBLISHED)
    assert published["counts"] == {
        "claims": 8,
        "published": 5,
        "rejected": 3,
        "unmatched_verdicts": 0,
    }


def test_a_claim_joining_the_filing_and_consumer_prices_is_published_citing_both(
    miskatonic: Run,
) -> None:
    published = briefing(miskatonic)
    (joined,) = [claim for claim in published["published"] if claim["id"] == "c7"]
    cited = {published["sources"][number - 1]["source"] for number in joined["sources"]}

    assert cited == {"revenue", "cpi"}


def test_federal_contracts_that_went_to_other_companies_are_rejected_by_the_judge(
    miskatonic: Run,
) -> None:
    (rejected,) = [claim for claim in briefing(miskatonic)["rejected"] if claim["id"] == "c4"]

    assert rejected["by"] == "judge"
    assert rejected["reason"] == f"unsupported: {CONTRACTS_REASON}"


def test_a_figure_its_source_does_not_hold_is_rejected_by_its_citation(
    miskatonic: Run,
) -> None:
    (rejected,) = [claim for claim in briefing(miskatonic)["rejected"] if claim["id"] == "c5"]

    assert rejected["by"] == "citation"
    assert "quote_not_found" in rejected["reason"]


def test_the_brief_holds_what_was_published_and_nothing_rejected(
    miskatonic: Run,
) -> None:
    brief = briefing(miskatonic)["brief"]

    assert brief.startswith("# Apple Inc., briefly\n")

    for claim, text, _ in DRAFT:
        assert (text in brief) is (claim in PUBLISHED), claim


def test_each_source_it_lists_is_the_digest_of_what_pipeworx_sent(
    miskatonic: Run,
) -> None:
    listed = briefing(miskatonic)["sources"]

    assert {source["source"] for source in listed} == set(SOURCES) - {"profile"}

    for source in listed:
        sent = bytes_sent(source["source"])
        digest = hashlib.sha256(sent).hexdigest()

        assert source["digest"] == digest, source["source"]
        assert miskatonic.store.get(digest) == sent, source["source"]


def test_no_recorded_answer_holds_a_key() -> None:
    for source in SOURCES:
        answer = (FIXTURES / f"{source}.json").read_text(encoding="utf-8")

        assert KEY not in answer, source
        assert "Bearer" not in answer, source
        assert recorded(source)["url"] == PACKS.get(source, CATALOG), source


def test_a_value_for_a_month_fred_has_none_for_is_rejected_by_its_citation(
    miskatonic: Run,
) -> None:
    (rejected,) = [claim for claim in briefing(miskatonic)["rejected"] if claim["id"] == "c8"]

    assert rejected["by"] == "citation"
    assert "quote_not_found" in rejected["reason"]
