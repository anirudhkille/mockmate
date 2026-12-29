"""Background workers: the UI thread never runs the model itself.

Pattern: a QObject worker is moved into a QThread. Its `run` slot does the
blocking work and reports back with signals, which Qt delivers on the UI
thread. Long generations stream chunks, so the Stop button can cancel
between tokens via a threading.Event.
"""
from __future__ import annotations

from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QThread, Signal, Slot

import documents
import memory
import rag
import resume_parser
from interviewer import Interviewer, clean_question
from llm import LLM, LLMError
from scorer import Scorer, ScoringError


class ModelLoader(QObject):
    """Loads the GGUF file once; this is the slowest step at startup."""

    loaded = Signal(object)  # the LLM instance
    failed = Signal(str)
    finished = Signal()

    def __init__(self, settings: dict) -> None:
        super().__init__()
        self.settings = settings

    @Slot()
    def run(self) -> None:
        try:
            llm = LLM(
                self.settings["model_path"],
                n_ctx=int(self.settings["n_ctx"]),
                n_threads=int(self.settings["n_threads"]),
                temperature=float(self.settings["temperature"]),
            )
        except LLMError as exc:
            self.failed.emit(str(exc))
        else:
            self.loaded.emit(llm)
        finally:
            self.finished.emit()


class QuestionStreamer(QObject):
    """Generates the next question and streams it token by token."""

    chunk = Signal(str)
    question_ready = Signal(str)
    retrieved = Signal(list)  # chunks used to ground this question (debug/DB)
    cancelled = Signal()
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        llm: LLM,
        interviewer: Interviewer,
        source: str,
        *,
        weak_topics: list[str] | None = None,
        previous: tuple[str, str] | None = None,
    ) -> None:
        super().__init__()
        self.llm = llm
        self.interviewer = interviewer
        self.source = source  # "first" | "next" | "follow_up"
        self.weak_topics = weak_topics
        self.previous = previous
        self._stop = Event()

    @Slot()
    def run(self) -> None:
        try:
            if self.source == "first":
                system, prompt = self.interviewer.first_question_prompt(self.weak_topics)
            elif self.source == "follow_up" and self.previous is not None:
                system, prompt = self.interviewer.follow_up_prompt(*self.previous)
            else:
                system, prompt = self.interviewer.next_question_prompt()
            self.retrieved.emit(list(self.interviewer.last_retrieved))

            parts: list[str] = []
            for piece in self.llm.stream(
                prompt, system=system, max_tokens=200, stop_event=self._stop
            ):
                parts.append(piece)
                self.chunk.emit(piece)
            if self._stop.is_set():
                self.cancelled.emit()
            else:
                self.question_ready.emit(clean_question("".join(parts)))
        except LLMError as exc:
            if self._stop.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        finally:
            self.finished.emit()

    def cancel(self) -> None:
        self._stop.set()


class AnswerScorer(QObject):
    """Grades one answer; cancellation is checked between streamed tokens."""

    graded = Signal(dict)
    cancelled = Signal()
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        scorer: Scorer,
        *,
        role: str,
        difficulty: str,
        question: str,
        answer: str,
    ) -> None:
        super().__init__()
        self.scorer = scorer
        self.role = role
        self.difficulty = difficulty
        self.question = question
        self.answer = answer
        self._stop = Event()

    @Slot()
    def run(self) -> None:
        try:
            result = self.scorer.score(
                role=self.role,
                difficulty=self.difficulty,
                question=self.question,
                answer=self.answer,
                stop_event=self._stop,
            )
        except (ScoringError, LLMError) as exc:
            if self._stop.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        else:
            self.graded.emit(result)
        finally:
            self.finished.emit()

    def cancel(self) -> None:
        self._stop.set()


class ProfileIngestor(QObject):
    """Extract, clean, chunk, embed and store one resume or job description."""

    progress = Signal(str)
    processed = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self,
        profile_id: int,
        source: str,
        *,
        path: str | Path | None = None,
        text: str | None = None,
    ) -> None:
        super().__init__()
        self.profile_id = profile_id
        self.source = source  # "resume" | "jd"
        self.path = str(path) if path is not None else None
        self.text = text

    @Slot()
    def run(self) -> None:
        try:
            if self.source not in ("resume", "jd"):
                raise ValueError("source must be 'resume' or 'jd'")
            label = "resume" if self.source == "resume" else "job description"
            if self.text is not None:
                self.progress.emit(f"Cleaning pasted {label}...")
                raw = documents.validate_pasted_text(
                    self.text,
                    label="Job description" if self.source == "jd" else "Resume text",
                )
            else:
                self.progress.emit(f"Extracting {label} text locally...")
                raw = documents.extract_from_path(self.path or "")
            self.progress.emit("Cleaning text...")
            cleaned = documents.clean_text(raw)
            if not cleaned:
                raise documents.DocumentError(
                    f"No readable text was found in the {label}."
                )
            chunks = documents.chunk_text(cleaned)
            if not chunks:
                raise documents.DocumentError(
                    f"No readable text was found in the {label}."
                )
            self.progress.emit(f"Embedding {len(chunks)} chunk(s) locally...")
            vectors = rag.embed_texts(chunks)
            rows = [
                (index, chunk, rag.serialize_vector(vectors[index]))
                for index, chunk in enumerate(chunks)
            ]
            memory.replace_chunks(self.profile_id, self.source, rows)
            if self.source == "resume":
                memory.set_resume_text(self.profile_id, cleaned)
            self.processed.emit(
                {
                    "profile_id": self.profile_id,
                    "source": self.source,
                    "chunks": len(rows),
                    "chars": len(cleaned),
                    "counts": memory.chunk_counts(self.profile_id),
                }
            )
        except (documents.DocumentError, rag.RagError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Could not process the document: {exc}")
        finally:
            self.finished.emit()


class ResumeStructurer(QObject):
    """Ask the loaded LLM to extract skills/projects/companies/years as JSON."""

    extracted = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, llm, resume_text: str) -> None:
        super().__init__()
        self.llm = llm
        self.resume_text = resume_text

    @Slot()
    def run(self) -> None:
        try:
            facts = resume_parser.extract_resume_facts(self.llm, self.resume_text)
        except (resume_parser.ResumeParseError, LLMError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Could not extract resume facts: {exc}")
        else:
            self.extracted.emit(facts)
        finally:
            self.finished.emit()


def start_worker(worker: QObject) -> QThread:
    """Run worker.run in a fresh QThread and return the thread.

    The caller must keep a reference to both the thread and the worker
    until the thread finishes (MainWindow does this).
    """
    thread = QThread()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread
