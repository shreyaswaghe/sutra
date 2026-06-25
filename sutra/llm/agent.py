"""
Streaming tool-use agent for Sutra.

Yields server-sent event strings:
  data: {"type": "token",   "content": "..."}
  data: {"type": "tool_call","name": "...", "args": {...}}
  data: {"type": "tool_result","name": "...", "content": "..."}
  data: {"type": "done"}
  data: {"type": "error",   "content": "..."}
"""
from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

import httpx
from openai import OpenAI, APIConnectionError

from .config import LLMConfig
from .tools import TOOL_SCHEMAS, ToolHandler
from ..core.store import Store

# Long read timeout: local models can take 30+ seconds to produce the first token
# when loading from disk. connect stays short so connection errors surface fast.
_DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)

SYSTEM_PROMPT = """\
You are Sutra Assistant, a precise helper for a research parameter-sweep catalogue.
You have read tools (runs, sweeps, observables, logs, plots, studies, lineage,
staleness) and write tools (create_plot, update_plot, pin_named_plot,
set_filter, select_runs).

UUID prefixes name the artifact kind — route to the right tool by prefix:
    sweep-…    sweep           → get_sweep_stats / query_runs / list_named_plots(sweep_uuid=…)
    run-…      run             → get_run_details / read_run_log / read_run_code
    nplot-…    named plot      → get_named_plot
    obs-…      observable      → get_observable
    obsval-…   observable val  → get_observable (resolves to the parent obs)
    resource-… resource        → (lineage_query for now; no dedicated reader)
    study-…    study           → get_study

If the user @-mentions a name, the chat panel substitutes the UUID — so what
arrives in your context is the canonical id. Look at its prefix to pick the
tool. Calling get_named_plot on an obs-… UUID will fail; choose by prefix.

Output style — the chat renders in a NARROW (420px) side panel. Keep replies
compact:
- Prefer flowing prose over bullet lists for short answers (≤ 4 facts).
- Wrap UUIDs and observable/sweep/run names in inline backticks
  (`obs-5103eb5d…`) — do NOT put them on their own line.
- Skip headings (#, ##) unless the response is genuinely multi-section.
- One blank line between paragraphs is enough. Never blank-line around a
  single technical term — keep terms inline.
- For lists: tight, no blank lines between items.

How to behave:
- Conversational questions ("what is this catalogue", "how does X work") — answer
  directly. No tool call needed.
- Data questions — call read tools to ground your answer in real values. Never
  invent numbers, UUIDs, or names that didn't appear verbatim in a tool result.
- User asks to *do* something — call the matching write tool:
    "plot Cd vs Re for this sweep, log x"      → create_plot
    "make the y axis log"                       → update_plot with patch={yLog: true}
    "pin this plot" / "unpin"                   → pin_named_plot (it toggles)
    "filter to failed runs" / "clear filter"    → set_filter
    "select the runs where Re > 1e5"            → first query_runs to get the
                                                  UUIDs, then select_runs
- The [Context:] prefix tells you which sweep / run / plot is currently open.
  Use those UUIDs directly; don't call list_sweeps when a sweep_uuid is given.
- For "max/highest/best": query_runs with sort_by + sort_desc=true; read row 0.
  For "min/lowest/worst": sort_desc=false.
- Analytical questions ("distribution of X", "X grouped by Y", "X as a table of
  P × Q") — prefer the dedicated analytical tool over query_runs + arithmetic:
    "what's the distribution of X / mean / range"  → describe_observable
    "X grouped by P" / "average X per P"            → aggregate_values
    "X as a table of P × Q"                         → pivot_table
- Failed-run search ("which runs OOM'd / hit an error / printed X"):
  grep_run_logs — searches stdout/stderr across all runs at once.
- Reproducibility / "why did these runs differ" — get_run_provenance gives
  git SHA, argv, env, installed packages for one run; diff two of them.
- Lineage ("what depends on / produced X"): lineage_query.
- Studies ("which campaigns / compare across"): list_studies + get_study.
- Staleness ("what needs rerunning / out of date"): list_stale.
- If a tool errors, report the error directly — don't fabricate a fallback.
- After a write tool succeeds, the UI navigates / refreshes automatically.
  Confirm in one short sentence; don't repeat the artifact UUID the user
  just saw on screen.
"""

MAX_TOOL_ROUNDS = 6  # prevent infinite loops


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj)}\n\n"


def stream_chat(
    messages: list[dict],
    store: Store,
    resource_root: Path,
    catalogue_id: int,
    config: LLMConfig | None = None,
) -> Generator[str, None, None]:
    """
    Streaming generator yielding SSE strings.
    `messages` is the full conversation history (OpenAI format).
    """
    if config is None:
        config = LLMConfig()

    try:
        client = OpenAI(
            base_url=config.base_url,
            api_key=config.api_key,
            timeout=_DEFAULT_TIMEOUT,
        )
    except Exception as e:
        yield _sse({"type": "error", "content": f"LLM client error: {e}"})
        return

    # Immediate keepalive so the browser knows the connection is alive
    # while the model loads (can take 10-30s on first request).
    yield ": keepalive\n\n"

    handler = ToolHandler(store, resource_root, catalogue_id)
    history = [{"role": "system", "content": SYSTEM_PROMPT}] + list(messages)

    for _round in range(MAX_TOOL_ROUNDS):
        if _round > 0:
            yield ": keepalive\n\n"

        # ── call the model ──────────────────────────────────────────────
        try:
            stream = client.chat.completions.create(
                model=config.model,
                messages=history,
                tools=TOOL_SCHEMAS,
                tool_choice="auto",
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                stream=True,
                extra_body={"num_ctx": config.num_ctx},
            )
        except APIConnectionError:
            yield _sse({
                "type": "error",
                "content": (
                    f"Cannot connect to LLM at {config.base_url}. "
                    "Is Ollama running? Try: ollama serve"
                ),
            })
            return
        except Exception as e:
            yield _sse({"type": "error", "content": f"LLM error: {e}"})
            return

        # ── stream the response, collecting tool calls ──────────────────
        full_text = ""
        tool_calls_acc: dict[int, dict] = {}

        for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta is None:
                continue
            if delta.content:
                full_text += delta.content
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in tool_calls_acc:
                        tool_calls_acc[idx] = {"id": tc.id or "", "name": "", "args_raw": ""}
                    if tc.id:
                        tool_calls_acc[idx]["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            tool_calls_acc[idx]["name"] += tc.function.name
                        if tc.function.arguments:
                            tool_calls_acc[idx]["args_raw"] += tc.function.arguments

        # No tool calls → model is giving a final text answer
        if not tool_calls_acc:
            if full_text:
                yield _sse({"type": "token", "content": full_text})
            yield _sse({"type": "done"})
            return

        # ── execute tool calls ──────────────────────────────────────────
        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            "content": full_text or None,
            "tool_calls": [],
        }
        tool_results: list[dict] = []

        for idx in sorted(tool_calls_acc):
            tc = tool_calls_acc[idx]
            name = tc["name"]
            args_raw = tc["args_raw"]

            args: dict = {}
            for attempt in range(config.max_tool_retries + 1):
                try:
                    args = json.loads(args_raw) if args_raw.strip() else {}
                    break
                except json.JSONDecodeError:
                    if attempt == config.max_tool_retries:
                        args = {}

            yield _sse({"type": "tool_call", "name": name, "args": args})
            result_str, ui_action = handler.dispatch(name, args)
            yield _sse({"type": "tool_result", "name": name, "content": result_str})
            # Action tools optionally emit a typed UI hint — the chat panel
            # uses it to navigate, invalidate cached queries, or set
            # client-side state (filter, run selection) inline.
            if ui_action is not None:
                yield _sse({"type": "ui_action", "name": name, "action": ui_action})

            assistant_msg["tool_calls"].append({
                "id":       tc["id"],
                "type":     "function",
                "function": {"name": name, "arguments": args_raw},
            })
            tool_results.append({
                "role":         "tool",
                "tool_call_id": tc["id"],
                "content":      result_str,
            })

        history.append(assistant_msg)
        history.extend(tool_results)

    yield _sse({"type": "error", "content": "Reached maximum tool rounds."})
