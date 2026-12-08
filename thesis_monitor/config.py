"""Central configuration.

Every other module imports its settings from here instead of reading os.environ
directly, so there is exactly one place where a setting can come from. Values
are read once, when this module is first imported.

Spec: docs/spec.md section 6.3.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# The repo root is the parent of the thesis_monitor/ package directory. We work
# everything out from here so the code runs the same no matter which directory
# you launch it from.
REPO_ROOT = Path(__file__).resolve().parent.parent

# Load .env if it exists. Values already in the real environment win, which is
# what we want: it lets you override a setting for one command without editing
# the file.
load_dotenv(REPO_ROOT / ".env", override=False)


def _env(name: str, default: str = "") -> str:
    """Read an env var and strip surrounding whitespace and quote marks.

    python-dotenv already strips quotes it recognises, but a value pasted with
    stray quotes is a common setup mistake, so we clean it up here too.
    """
    value = os.getenv(name, default) or ""
    return value.strip().strip('"').strip("'")


# --- secrets and identity (from .env, never committed) ---------------------

SEC_USER_AGENT = _env("SEC_USER_AGENT")
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")

# The exact placeholder shipped in .env.example. If SEC_USER_AGENT still equals
# this, the user copied the template but never filled it in, which we must
# treat as "not set" rather than send to the SEC.
_UA_PLACEHOLDER = "ThesisMonitor MIT-Sloan your_email@mit.edu"


# --- models (Workstream B uses these; kept here so there is one config) ------

MODEL_STRONG = _env("MODEL_STRONG", "claude-opus-5-5")
MODEL_FAST = _env("MODEL_FAST", "claude-haiku-5-5")

# Other notable items per filing (notable.py, Tool_Changes item 10): one extra fast-model
# call per filing. Off unless NOTABLE_ITEMS=1, so existing runs and the eval cost the same.
NOTABLE_ITEMS = _env("NOTABLE_ITEMS", "0") == "1"


# --- paths ------------------------------------------------------------------

# Relative paths in .env are resolved against the repo root, so "data/x.db"
# means the same thing wherever you run from.
def _path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else REPO_ROOT / p


DB_PATH = _path(_env("DB_PATH", "data/thesis_monitor.db"))
CACHE_DIR = _path(_env("CACHE_DIR", "data/cache"))


# --- fixed tuning constants (spec section 6.3) ------------------------------

# The SEC caps automated access at 10 requests/second (docs/spec.md section 5).
# We run at half that so a burst or a retry can never push us over the line.
SEC_MAX_RPS = 5

# Assessor tool-call budget before code forces submit_assessment.
ASSESS_MAX_TOOL_CALLS = 4

# Word budget for the evidence excerpts handed to the assessor.
EXCERPT_WORD_BUDGET = 6000


def require_sec_user_agent() -> str:
    """Return the SEC User-Agent, or raise with instructions if it is unusable.

    The SEC asks automated clients to identify themselves with a name and a real
    contact email, and may block traffic that does not. edgar_client calls this
    before every request, so we fail loudly at setup time rather than quietly
    getting rate-limited or banned later.
    """
    ua = SEC_USER_AGENT

    if not ua or ua == _UA_PLACEHOLDER:
        raise RuntimeError(
            "SEC_USER_AGENT is not set.\n"
            "The SEC requires a contact name and email on automated requests.\n"
            "Fix: copy .env.example to .env and set, for example:\n"
            '  SEC_USER_AGENT="ThesisMonitor MIT-Sloan you@example.edu"'
        )

    if "@" not in ua:
        raise RuntimeError(
            f"SEC_USER_AGENT must contain a contact email address. Got: {ua!r}\n"
            'Example: SEC_USER_AGENT="ThesisMonitor MIT-Sloan you@example.edu"'
        )

    return ua
