"""Claude API wrapper. Every attempt is logged to the llm_calls table (tokens, latency, errors)."""
import inspect
import json
import time
import uuid
from contextlib import closing
from typing import Any, Callable

import anthropic
from pydantic import BaseModel, ValidationError

from thesis_monitor import db


def _log_call(run_id: str, step: str, model: str, usage, latency_ms: int, error: str | None) -> None:
    """Write one row to llm_calls. ok=1 when error is None."""
    with closing(db.connect()) as conn:
        db.init_db(conn)
        conn.execute(
            "INSERT INTO llm_calls (call_id, run_id, step, model, input_tokens, output_tokens,"
            " latency_ms, ok, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, run_id, step, model,
             usage.input_tokens if usage else None, usage.output_tokens if usage else None,
             latency_ms, int(error is None), error),
        )
        conn.commit()


def call_structured(step: str, model: str, system: str, user: str,
                    tool_name: str, output_model: type[BaseModel],
                    run_id: str, max_tokens: int = 2000) -> BaseModel:
    """One Claude call whose answer is validated against output_model.
    Retries once with the validation error. Logs tokens and latency to llm_calls.

    Uses the API's structured outputs (messages.parse) instead of the forced tool
    call in docs/spec.md 4.1, because claude-opus-5-5 rejects forced tool_choice.
    tool_name is kept only so the signature matches the spec; it is not sent.
    Network errors and rate limits are already retried by the SDK (2 retries).
    """
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment / .env
    prompt = user
    error = None
    for _ in range(2):  # first try + one retry
        start = time.monotonic()
        usage = None
        try:
            resp = client.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=output_model,
            )
            usage = resp.usage
            if resp.parsed_output is None:  # e.g. hit max_tokens or the model refused
                raise ValueError(f"no parsed output (stop_reason={resp.stop_reason})")
            _log_call(run_id, step, model, usage, int((time.monotonic() - start) * 1000), None)
            return resp.parsed_output
        except anthropic.APIError as e:  # API/network failure after SDK retries: log, then stop
            _log_call(run_id, step, model, usage, int((time.monotonic() - start) * 1000), repr(e))
            raise
        except ValueError as e:  # pydantic ValidationError is a ValueError too
            error = str(e)
            _log_call(run_id, step, model, usage, int((time.monotonic() - start) * 1000), error)
        # Second attempt: show the model what was wrong with its first answer.
        prompt = (f"{user}\n\nYour previous answer failed validation with this error:\n{error}\n"
                  "Return an answer that satisfies the schema.")
    raise ValueError(f"{step}: invalid output after retry: {error}")


EXTRA_TURNS = 3  # turns allowed beyond the tool budget: nudges and fixing an invalid submit


def _result(tool_use_id: str, content: Any, is_error: bool = False) -> dict:
    return {"type": "tool_result", "tool_use_id": tool_use_id,
            "content": content if isinstance(content, str) else json.dumps(content),
            "is_error": is_error}


def run_tool_loop(step: str, model: str, system: str, user: str,
                  tools: list[dict], handlers: dict[str, Callable[..., Any]],
                  terminal_tool: str, output_model: type[BaseModel],
                  max_tool_calls: int, run_id: str) -> tuple[BaseModel, list[dict]]:
    """Let the model call tools until it calls terminal_tool, whose input must validate
    as output_model. Returns (validated output, tool trace of {tool, args, n_results}).

    tool_choice stays 'auto': claude-opus-5-5 rejects forced tool_choice (spec 4.1).
    Code enforces the rest: after max_tool_calls only terminal_tool is offered (and any
    other call gets an error); a reply without tool calls gets a nudge; an invalid
    submit gets the validation error back. Every API call is logged to llm_calls on its
    own connection, so the caller must not hold an uncommitted write while this runs.
    """
    client = anthropic.Anthropic()
    terminal = {"name": terminal_tool,
                "description": "Submit your final answer. Call exactly once; it ends the task.",
                "input_schema": output_model.model_json_schema()}
    messages: list[dict] = [{"role": "user", "content": user}]
    trace: list[dict] = []
    used = 0
    for _ in range(max_tool_calls + EXTRA_TURNS):
        start = time.monotonic()
        try:
            # 8000: models think by default, and thinking counts against max_tokens.
            offered = [terminal] if used >= max_tool_calls else [*tools, terminal]
            resp = client.messages.create(model=model, max_tokens=8000, system=system,
                                          tools=offered, messages=messages)
        except anthropic.APIError as e:
            _log_call(run_id, step, model, None, int((time.monotonic() - start) * 1000), repr(e))
            raise
        _log_call(run_id, step, model, resp.usage, int((time.monotonic() - start) * 1000), None)
        # The API rejects an empty assistant message on the next call; keep a placeholder.
        messages.append({"role": "assistant",
                         "content": resp.content or [{"type": "text", "text": "(no reply)"}]})

        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:  # stopped without submitting (end_turn, max_tokens, refusal)
            messages.append({"role": "user", "content": f"Call {terminal_tool} now with your final answer."})
            continue
        results = []
        for u in uses:
            if u.name == terminal_tool:
                try:
                    return output_model.model_validate(u.input), trace
                except ValidationError as e:
                    results.append(_result(u.id, f"Invalid {terminal_tool} input: {e}. Call it again, fixed.", True))
            elif used >= max_tool_calls:
                results.append(_result(u.id, f"Tool budget used up. Call {terminal_tool} now.", True))
            elif u.name not in handlers:
                results.append(_result(u.id, f"Unknown tool {u.name}.", True))
            else:
                used += 1
                try:  # check the model's argument names first; real bugs inside still raise
                    inspect.signature(handlers[u.name]).bind(**u.input)
                except TypeError as e:
                    out = {"error": f"bad arguments: {e}"}
                else:
                    out = handlers[u.name](**u.input)
                failed = isinstance(out, dict) and "error" in out
                trace.append({"tool": u.name, "args": u.input,
                              "n_results": 0 if failed else len(out) if isinstance(out, list) else 1})
                results.append(_result(u.id, out, failed))
        messages.append({"role": "user", "content": results})
    raise ValueError(f"{step}: no valid {terminal_tool} call after {max_tool_calls + EXTRA_TURNS} turns")
