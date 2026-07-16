"""
Configuration module — loads all environment variables from .env.
Never hardcodes secrets.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from project root
_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(_ROOT / ".env", override=True)

OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "google/gemma-4-26b-a4b-it:free")

PROJECT_ROOT: Path = _ROOT
KNOWLEDGE_BASE_DIR: Path = _ROOT / "knowledge_base"
DATABASE_DIR: Path = _ROOT / "database"
FAISS_INDEX_DIR: Path = _ROOT / "rag" / "faiss_index"
AUDIT_LOG_PATH: Path = _ROOT / "database" / "audit_logs.jsonl"

# Governance thresholds
GOODWILL_CREDIT_MAX_AUTO: float = 10.0
REFUND_HUMAN_APPROVAL_THRESHOLD: float = 100.0

# Confidence thresholds
CONFIDENCE_AUTO_RESOLVE: int = 90
CONFIDENCE_CLARIFY: int = 70


def check_api_key() -> bool:
    """Return True if the OpenRouter API key is configured."""
    return bool(OPENROUTER_API_KEY and OPENROUTER_API_KEY != "your_openrouter_api_key_here")
