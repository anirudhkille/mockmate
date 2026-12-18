# MockMate

An offline mock-interview coach for Windows. It runs a small local LLM with
llama.cpp, interviews you for a role, grades each answer and remembers your
weak topics between sessions.

**Status: Milestone 2 (desktop UI).** RAG over your resume/JD, voice and
.exe packaging come later.

After setup the app makes **no network calls**: no cloud APIs, no telemetry.

## What it does

- Mock interview in the terminal or the desktop UI, one question at a time
- a follow-up question when your answer is short
- each answer graded 1-10 on clarity, structure, correctness and depth
  (the model is forced to reply with strict JSON)
- everything stored in SQLite (`data/mockmate.db`)
- the next session opens with your weakest topics and re-asks due
  low-scoring questions (simple spaced repetition)
- RAM usage printed at startup/exit (terminal) or in the status bar (UI)

## Milestone 2: desktop UI (PySide6)

`python app.py` opens a dark-themed desktop app:

- **Home** - role (presets or free text), difficulty, 3-10 questions, your
  last 5 sessions with average scores, and your top 3 weak topics.
- **Interview** - one question at a time, streamed live as the model writes
  it; multi-line answer box; Submit, Skip and Stop buttons; question counter.
- **Feedback** - score with a colored bar, strengths, improvements, and a
  collapsible model answer.
- **Summary** - overall score, per-question scores, this session's weakest
  topics, and a "Practice weak topics" button that starts a focused session.
- **History** - every past session; click one to see its questions, your
  answers and the feedback.

The model loads once at startup on a background thread and stays loaded.
All model work runs in worker threads, so the window never freezes, and the
Stop button cancels generation between tokens. Settings (model path, context
size, temperature, threads) are saved to `data/settings.json` - no code
editing. RAM usage is shown in the status bar, refreshed every 2 seconds.

The original terminal version is still available: `python app.py --terminal`.

## Requirements

- Windows 10/11, 8 GB RAM, CPU only
- 64-bit Python 3.11 or 3.12
- ~2.5 GB free disk for the model plus dependencies
- Internet **once**, to install packages and download the model

## Setup (PowerShell)

```powershell
cd D:\AnirudhKille\mockmate

# 1. Virtual environment
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If PowerShell blocks the script, allow it for this window only:
#   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 2. pip itself
python -m pip install --upgrade pip

# 3. llama-cpp-python: prebuilt CPU wheel, no C++ compiler needed
pip install llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu

# 4. Everything else (psutil, PySide6)
pip install -r requirements.txt
```

If step 3 has no wheel for your Python version, use Python 3.11 (wheels are
published per Python version), or build from source with Visual Studio Build
Tools (not recommended here).

## Get a model (one download, then offline forever)

Recommended for 8 GB RAM / CPU:

- **Qwen2.5-3B-Instruct, Q4_K_M quantized** (~1.9 GB) - good instruction
  following and JSON output for its size.
  On Hugging Face, search for `Qwen2.5-3B-Instruct-GGUF`, open the Files tab
  and download the file ending in `q4_k_m.gguf`.

Alternatives that also fit the RAM budget:

- Llama-3.2-3B-Instruct Q4_K_M (requires accepting Meta's license on HF)
- any other 3-4B instruct model as a single `.gguf` file

Put the file here:

```
models\qwen2.5-3b-instruct-q4_k_m.gguf
```

The file name must match `config.MODEL_PATH` (that default) - or rename your
file to match, or point MockMate at it:

```powershell
$env:MOCKMATE_MODEL = "D:\models\my-model.gguf"
```

(In the UI you can also pick it in Settings.)

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python app.py              # desktop UI
python app.py --terminal   # terminal version
```

In the UI: pick a role, difficulty and number of questions, press
"Start interview", answer, read the feedback, press "Next question".
In the terminal: type your answer over as many lines as you want, then press
Enter on an empty line (an empty line straight away skips).

## How to test it

Terminal / shared behaviour:

1. **Missing model handling** - run with no `.gguf` in `models\`. You should
   get a friendly error (a dialog in the UI, `[error] ...` in the terminal),
   not a traceback.
2. **Full interview** - add the model, answer 5 questions. Give one very
   short answer on purpose; the next turn should be a follow-up.
3. **Memory between sessions** - run a second interview. The home screen /
   terminal should show weak topics, and a day later a low-scoring question
   becomes due for review.
4. **Inspect the database** (optional):

   ```powershell
   python -c "import sqlite3; c = sqlite3.connect('data/mockmate.db'); print(c.execute('select topic, attempts, total_score*1.0/attempts from topics order by 3').fetchall())"
   ```

UI specifically:

5. **No freezing** - while a question is generated or an answer is graded,
   the window stays responsive (drag it, click Stop). The question text
   appears token by token.
6. **Stop** - press Stop while a question is generating: you return home.
   Press Stop while grading: your answer stays in the box for another try.
7. **Settings** - open Settings, change temperature, save: it applies
   immediately. Change context size or model path: the model reloads and the
   Start button is disabled with "Loading model..." until it is ready.
8. **History** - finish a session, open History, click it, and check that
   your questions, answers and feedback are there.
9. **RAM** - the status bar shows MockMate's RAM use and updates every
   2 seconds (model loaded: a few GB).

## Expected RAM use

The model file is ~2 GB; the process typically sits around 3-3.5 GB with a
4096-token context plus the Qt UI, inside the 3.5-4 GB budget. Close the
browser if the machine feels tight. `config.py` holds the context size,
thread count and temperature defaults if you want to trade speed for memory.

## Project layout

```
app.py               entry point: desktop UI (or --terminal)
terminal_app.py      terminal interview loop (Milestone 1)
config.py            paths and all tunable defaults
llm.py               llama.cpp wrapper: load once, generate, stream, cancel
prompts.py           every prompt sent to the model
interviewer.py       question and follow-up generation
scorer.py            strict JSON grading with validation and one retry
memory.py            SQLite schema, weak topics, spaced repetition
ui/
  main_window.py     session state machine, model lifecycle, status bar
  home_view.py       role/difficulty/count, recent sessions, weak topics
  interview_view.py  question, answer box, Submit/Skip/Stop
  feedback_view.py   score bar, strengths, improvements, model answer
  summary_view.py    overall score, per-question scores, practice button
  history_view.py    past sessions and their details
  workers.py         QThread workers (model load, question stream, grading)
  settings.py        data/settings.json load/save
  settings_dialog.py model path, context, temperature, threads
  styles.py          dark theme and score colors
  widgets.py         score meter and topic pills shared by views
data/                mockmate.db and settings.json live here
models/              put the .gguf file here
```

## Troubleshooting

- **`Model file not found`** - check the file name and folder, or set
  `MOCKMATE_MODEL` / use Settings in the UI.
- **`Could not load the model ... DLL load failed`** - install the Microsoft
  Visual C++ Redistributable (x64), and make sure you used the CPU wheel
  command above with a matching Python version.
- **pip tries to compile (asks for CMake / Visual Studio)** - the prebuilt
  wheel was not found for your Python version. Re-run the wheel install with
  Python 3.11 or 3.12 active in the venv.
- **Very slow answers** - generation speed depends mostly on the CPU. Try
  fewer threads (physical cores often beat hyperthreads), a smaller context,
  or a smaller model - all in Settings / `config.py`.
- **`response_format` / JSON errors** - upgrade llama-cpp-python:
  `pip install --upgrade llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu`.
- **Qt plugin error on launch** - make sure PySide6 installed fully
  (`pip install --force-reinstall PySide6`) and run from the venv.
