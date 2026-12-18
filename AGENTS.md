# AGENTS.md

MockMate is a fully offline mock-interview coach for Windows: a local GGUF model via
llama-cpp-python, SQLite memory, and a PySide6 desktop UI (plus a terminal mode).

## Setup

- Use the project venv: `.venv\Scripts\python.exe` (Python 3.12). Do not assume the system Python has the dependencies.
- Dependencies are `llama-cpp-python` (CPU wheel from `https://abetlen.github.io/llama-cpp-python/whl/cpu` - the target machines have no C++ compiler), `psutil`, and `PySide6`. See `requirements.txt`.
- A GGUF model must exist locally (default `models/qwen2.5-3b-instruct-q4_k_m.gguf`, override with `MOCKMATE_MODEL` or Settings). It is git-ignored and never downloaded at runtime.

## Run

- UI: `.venv\Scripts\python.exe app.py`
- Terminal mode: `.venv\Scripts\python.exe app.py --terminal`

## Hard constraints

- 100% offline at runtime: no cloud APIs, telemetry, or network calls in app code. Never add a dependency that phones home.
- Target hardware: Windows 10/11, 8 GB RAM, CPU only. Total app RAM stays around 3.5-4 GB including the model. Keep `N_CTX` at 4096 and `N_GPU_LAYERS=0`; do not raise memory defaults casually.
- Forbidden stacks: PyTorch, transformers, LangChain, LlamaIndex. Keep the dependency set to llama-cpp-python + psutil + PySide6 (+ stdlib).

## Architecture

- `app.py` is only a launcher. The terminal flow lives in `terminal_app.py`; the UI starts at `ui/main_window.py` (`run()`), which owns the session state machine and wires the five views.
- Model calls never run on the UI thread. `ui/workers.py` has `ModelLoader` / `QuestionStreamer` / `AnswerScorer` as QObjects moved to QThreads via `start_worker`; tokens stream back as signals; cancellation is a `threading.Event` that `llm.stream()` checks between tokens.
- `llm.py` wraps one loaded `Llama` instance (singleton via `get_llm()`). Settings changes to model path/context/threads reload the model (the old one is freed with `gc.collect()` first so two ~2 GB models never coexist); temperature applies live.
- `memory.py` owns all SQLite access (`data/mockmate.db`, git-ignored). It opens a short-lived connection per call through the `_connect` context manager - keep that pattern for schema changes.
- Prompt text lives only in `prompts.py`; `interviewer.py` and `scorer.py` assemble prompts from it.

## Gotchas

- `prompts.py` templates go through `str.format` - literal braces in prompt text must be doubled (`{{` / `}}`).
- `data/settings.json` and `data/mockmate.db` are git-ignored runtime state; deleting the db resets all history.
- The QComboBox arrow is hand-painted (`ComboBox` in `ui/widgets.py`): styling `::drop-down` in QSS suppresses Qt's native arrow, so do not remove the custom `paintEvent`.
- Offscreen UI screenshots need `QT_QPA_PLATFORM=offscreen` and `QT_QPA_FONTDIR=C:\Windows\Fonts` (otherwise text renders as tofu boxes).
- There is no test suite in the repo. Verify with `.venv\Scripts\python.exe -m py_compile <files>` and by launching the app; a GGUF model is required for an end-to-end interview.
