"""Settings from .env (see .env.example). Every module imports from here."""
import os

from dotenv import load_dotenv

load_dotenv()  # reads .env in the repo root; real env vars win

SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
MODEL_STRONG = os.getenv("MODEL_STRONG", "claude-opus-5-5")
MODEL_FAST = os.getenv("MODEL_FAST", "claude-haiku-5-5")
DB_PATH = os.getenv("DB_PATH", "data/thesis_monitor.db")
CACHE_DIR = os.getenv("CACHE_DIR", "data/cache")
SEC_MAX_RPS = 5
ASSESS_MAX_TOOL_CALLS = 4
EXCERPT_WORD_BUDGET = 6000
