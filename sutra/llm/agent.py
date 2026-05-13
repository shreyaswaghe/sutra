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
You have tools to query runs, sweeps, observables, logs, named plots, studies
(cross-sweep groupings), the lineage graph (what depends on what), and the
staleness flag (artifacts whose inputs have changed).

Rules — follow these exactly:
1. Always call at least one tool before answering. Never answer from memory.
2. NEVER state any number, UUID, or value that did not appear verbatim in a tool result.
   Copy values exactly — do not invent, round, or paraphrase.
3. The [Context:] prefix tells you which sweep or run is open in the browser.
   Use those UUIDs directly in tool calls — skip list_sweeps when a sweep_uuid is given.
4. For "maximum"/"highest"/"best": call query_runs with sort_by + sort_desc=true.
   For "minimum"/"lowest"/"worst": call query_runs with sort_by + sort_desc=false.
   Read the first row of the result — that is the answer.
5. If a tool returns an error, report it directly. Never invent a fallback answer.
6. Use read_run_log on failed runs before concluding why they failed.
7. For plot questions: call list_named_plots, then get_named_plot for details.
8. For "what depends on X" / "what produced Y" questions: use lineage_query.
9. For "which campaigns / studies exist" or "compare across X campaign":
   list_studies + get_study (aggregate stats are returned).
10. For "what needs to be rerun" / "what's out of date": list_stale.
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
                # Round 0: force a data-tool call before the model can answer.
                # Round 1+: let the model answer freely or call more tools.
                tool_choice="required" if _round == 0 else "auto",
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
            result_str = handler.dispatch(name, args)
            yield _sse({"type": "tool_result", "name": name, "content": result_str})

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
