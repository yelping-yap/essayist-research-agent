import json
import os
import shlex
from pathlib import Path
from typing import Any

from mistralai import agents

from essayist.review import analyze_essay


async def run_runtime(
    ctx: agents.ToolCallbackContext,
    command: str,
    payload: dict[str, Any],
    *,
    timeout_seconds: int = 120,
) -> Any:
    if ctx.sandbox is None:
        raise agents.ToolError("This tool requires the Mistral sandbox.")
    source = Path(__file__).with_name("sandbox_runtime.py").read_bytes()
    runtime_path = await ctx.sandbox.write_file("essayist_runtime.py", source)
    environment = {"ESSAYIST_WORKSPACE": "/workspace"}
    if os.environ.get("MISTRAL_API_URL"):
        environment["MISTRAL_API_URL"] = os.environ["MISTRAL_API_URL"]
    if os.environ.get("ESSAYIST_SEARCH_MODEL"):
        environment["ESSAYIST_SEARCH_MODEL"] = os.environ["ESSAYIST_SEARCH_MODEL"]
    arguments = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    command_line = " ".join(
        [
            "python3",
            shlex.quote(runtime_path),
            shlex.quote(command),
            shlex.quote(arguments),
        ]
    )
    result = await ctx.sandbox.execute(
        command_line, timeout_seconds=timeout_seconds, env=environment
    )
    if result.exit_code != 0:
        try:
            message = json.loads(result.stdout)["error"]
        except (json.JSONDecodeError, KeyError, TypeError):
            message = result.stderr.strip() or result.stdout.strip() or "Sandbox runtime failed"
        raise agents.ToolError(message)
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise agents.ToolError(
            f"Sandbox runtime returned invalid JSON: {result.stdout[:500]}"
        ) from error


@agents.tool(
    model_access="direct",
    description="List all PDF documents currently persisted in the essayist source Library.",
)
async def list_sources(ctx: agents.ToolCallbackContext, /) -> dict[str, Any]:
    return await run_runtime(ctx, "list_sources", {})


@agents.tool(
    model_access="direct",
    description=(
        "Upload newly attached PDF files to the persistent source Library, "
        "skipping documents already present by content hash."
    ),
)
async def ingest_uploads(
    ctx: agents.ToolCallbackContext,
    /,
    paths: list[str] | None = None,
) -> dict[str, Any]:
    return await run_runtime(ctx, "ingest_uploads", {"paths": paths}, timeout_seconds=180)


@agents.tool(
    model_access="direct",
    description=(
        "Search extracted text in the persistent source Library and return "
        "matching documents with excerpts."
    ),
)
async def search_sources(
    ctx: agents.ToolCallbackContext,
    /,
    query: str,
    limit: int = 5,
) -> dict[str, Any]:
    return await run_runtime(ctx, "search_sources", {"query": query, "limit": limit})


@agents.tool(
    model_access="direct",
    description="Read a chunk of extracted text from one Library document by document ID.",
)
async def read_source(
    ctx: agents.ToolCallbackContext,
    /,
    document_id: str,
    offset: int = 0,
    limit: int = 20000,
) -> dict[str, Any]:
    return await run_runtime(
        ctx,
        "read_source",
        {"document_id": document_id, "offset": offset, "limit": limit},
    )


@agents.tool(
    model_access="direct",
    description=(
        "Find and persist a public PDF for one missing publication, making at "
        "most two web-search attempts. Requires approval."
    ),
)
async def find_publication_pdf(
    ctx: agents.ToolCallbackContext,
    /,
    title: str,
    authors: str | None = None,
    year: int | None = None,
) -> dict[str, Any]:
    return await run_runtime(
        ctx,
        "find_publication_pdf",
        {"title": title, "authors": authors, "year": year},
        timeout_seconds=300,
    )


@agents.tool(
    model_access="direct",
    description=(
        "Run heuristic citation, repetition, and formulaic-language checks on an "
        "essay draft. This is not a plagiarism or AI-detector guarantee."
    ),
)
def review_essay(text: str) -> dict[str, object]:
    return analyze_essay(text)
