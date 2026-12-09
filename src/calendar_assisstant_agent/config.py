"""Central configuration loaded from environment variables / .env."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = PROJECT_ROOT / "Reports"

# Free-tier Gemini model. Override with GEMINI_MODEL in .env if you hit quota limits
# (e.g. "gemini-3.5-flash-lite").
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
TEMPERATURE = float(os.getenv("GEMINI_TEMPERATURE", "0.2"))

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")


