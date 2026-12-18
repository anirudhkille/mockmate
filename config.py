"""Central configuration for MockMate.

Everything tunable lives here. The important paths can also be overridden
with environment variables, which is handy when experimenting:

    MOCKMATE_MODEL   path to the .gguf model file
    MOCKMATE_DB      path to the SQLite database
    MOCKMATE_THREADS number of CPU threads llama.cpp may use
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
MODELS_DIR = BASE_DIR / "models"

MODEL_PATH = Path(os.getenv("MOCKMATE_MODEL", str(MODELS_DIR / "qwen2.5-3b-instruct-q4_k_m.gguf")))
DB_PATH = Path(os.getenv("MOCKMATE_DB", str(DATA_DIR / "mockmate.db")))

# --- llama.cpp ---------------------------------------------------------
# Tuned for a Windows 10/11 machine with 8 GB RAM, CPU only.
N_CTX = 4096             # context window in tokens, capped for the RAM budget
N_THREADS = int(os.getenv("MOCKMATE_THREADS", str(max(1, min(8, (os.cpu_count() or 4) // 2)))))
N_BATCH = 512
N_GPU_LAYERS = 0         # CPU only
TEMPERATURE = 0.7
TOP_P = 0.9
MAX_TOKENS = 512         # per model reply
SCORER_TEMPERATURE = 0.2  # grading should be more deterministic

# --- Interview ---------------------------------------------------------
QUESTIONS_PER_SESSION = 5
FOLLOW_UP_MIN_WORDS = 35  # shorter answers get one follow-up question
DIFFICULTIES = ("easy", "medium", "hard")
DEFAULT_ROLE = "Software Engineer"
