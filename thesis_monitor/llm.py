"""Claude API wrapper. Every attempt is logged to the llm_calls table (tokens, latency, errors)."""
import time
import uuid
from contextlib import closing

import anthropic
from pydantic import BaseModel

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
