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

# --- Profiles, resume/JD retrieval (RAG) --------------------------------
# Embeddings run locally through ONNX (fastembed); no PyTorch.
EMBED_MODEL = os.getenv("MOCKMATE_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
EMBED_CACHE_DIR = Path(
    os.getenv("MOCKMATE_EMBED_CACHE", str(MODELS_DIR / "fastembed"))
)
CHUNK_WORDS = 300          # target words per chunk
CHUNK_OVERLAP_WORDS = 50   # words repeated at the start of the next chunk
RETRIEVE_K = 3             # top chunks pulled in before each question
RETRIEVE_MIN_BUDGET_TOKENS = 160  # below this, retrieved context is dropped
CONTEXT_TOKEN_BUDGET = 800   # max tokens of retrieved context in one prompt (prefill is the CPU bottleneck)
PROMPT_TOKEN_BUDGET = N_CTX - 512  # leaves room for the question reply
MAX_UPLOAD_MB = 15         # reject resume/JD files larger than this
MAX_EXTRACTED_CHARS = 200_000  # cap on text kept from one document
RESUME_MAX_CHARS = 7000    # resume text sent to the LLM for JSON extraction
DEBUG_RETRIEVAL = False    # show which chunks were retrieved for each question
