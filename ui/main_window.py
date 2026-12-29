"""Main window: owns the session state machine and wires views to workers.

Threading model:
- the model loads once in a background QThread at startup;
- every model call (question generation, grading) runs in its own QThread;
- workers report back over Qt signals, which are delivered on the UI thread;
- Stop sets a threading.Event that the worker checks between tokens.

Only one model job runs at a time, which keeps a CPU-only machine honest.
"""
from __future__ import annotations

import gc
import threading

import psutil
from PySide6.QtCore import QThread, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
)

import config
import memory
import rag
from interviewer import Interviewer
from llm import LLM
from scorer import Scorer
from . import styles
from .feedback_view import FeedbackView
from .history_view import HistoryView
from .home_view import HomeView
from .interview_view import InterviewView
from .profile_view import ProfileView
from .settings import load_settings, save_settings
from .settings_dialog import SettingsDialog
from .summary_view import SummaryView
from .workers import (
    AnswerScorer,
    ModelLoader,
    ProfileIngestor,
    QuestionStreamer,
    ResumeStructurer,
    start_worker,
)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MockMate - offline interview coach")
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            width = min(1080, int(available.width() * 0.92))
            height = min(760, int(available.height() * 0.92))
        else:
            width, height = 1080, 760
        self.resize(width, height)
        self.setMinimumSize(min(920, width), min(640, height))

        memory.init_db()
        self.settings = load_settings()
        self.llm: LLM | None = None

        # Background job bookkeeping. QThread objects must stay referenced
        # until they finish, otherwise Python may garbage-collect them.
        self._load_thread: QThread | None = None
        self._load_worker: ModelLoader | None = None
        self._job_thread: QThread | None = None
        self._job_worker: QuestionStreamer | AnswerScorer | None = None
        self._pending_worker = None  # starts when the running job winds down
        self._profile_thread: QThread | None = None
        self._profile_worker: ProfileIngestor | None = None
        self._struct_thread: QThread | None = None
        self._struct_worker: ResumeStructurer | None = None

        # Profile state
        self.profiles: list = []
        self.current_profile_id: int | None = None
        self.session_profile_id: int | None = None
        self.current_retrieved: list[dict] = []

        # Interview state
        self.role = config.DEFAULT_ROLE
        self.difficulty = "medium"
        self.total_questions = config.QUESTIONS_PER_SESSION
        self.turn = 1
        self.session_id: int | None = None
        self.interviewer: Interviewer | None = None
        self.scorer: Scorer | None = None
        self.current_question = ""
        self.is_follow_up = False
        self.review_of: int | None = None
        self.due_questions: list = []
        self.pending_follow_up: tuple[str, str] | None = None
        self.focus_topics: list[str] = []
        self.results: list[dict] = []
        self._answer_in_progress = ""

        self._build_ui()
        self._connect_signals()
        self._setup_status_bar()
        self._refresh_profiles()
        self._refresh_home()
        self._load_model()
        threading.Thread(target=rag.warm_up, daemon=True).start()

    # --- construction ---------------------------------------------------
    def _build_ui(self) -> None:
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.home_view = HomeView()
        self.interview_view = InterviewView()
        self.feedback_view = FeedbackView()
        self.summary_view = SummaryView()
        self.history_view = HistoryView()
        self.profile_view = ProfileView()
        for view in (
            self.home_view,
            self.interview_view,
            self.feedback_view,
            self.summary_view,
            self.history_view,
            self.profile_view,
        ):
            self.stack.addWidget(view)
        self.stack.setCurrentWidget(self.home_view)

    def _connect_signals(self) -> None:
        self.home_view.start_requested.connect(self._on_start_requested)
        self.home_view.history_requested.connect(self._show_history)
        self.home_view.settings_requested.connect(self._open_settings)
        self.home_view.profile_requested.connect(self._show_profile)
        self.home_view.profile_changed.connect(self._select_profile)
        self.profile_view.back_requested.connect(self._go_home)
        self.profile_view.profile_switch_requested.connect(self._select_profile)
        self.profile_view.profile_create_requested.connect(self._create_profile)
        self.profile_view.profile_rename_requested.connect(self._rename_profile)
        self.profile_view.profile_delete_requested.connect(self._delete_profile)
        self.profile_view.resume_requested.connect(self._ingest_resume)
        self.profile_view.jd_file_requested.connect(self._ingest_jd_file)
        self.profile_view.jd_text_requested.connect(self._ingest_jd_text)
        self.profile_view.extract_requested.connect(self._extract_facts)
        self.profile_view.save_facts_requested.connect(self._save_facts)
        self.interview_view.submit_requested.connect(self._on_submit_answer)
        self.interview_view.skip_requested.connect(self._on_skip_question)
        self.interview_view.stop_requested.connect(self._stop_generation)
        self.feedback_view.next_requested.connect(self._on_next_turn)
        self.summary_view.practice_requested.connect(self._on_practice_requested)
        self.summary_view.home_requested.connect(self._go_home)
        self.history_view.back_requested.connect(self._go_home)

    def _setup_status_bar(self) -> None:
        self.status_label = QLabel("Starting...")
        self.ram_label = QLabel()
        self.statusBar().addWidget(self.status_label, 1)
        self.statusBar().addPermanentWidget(self.ram_label)
        self._ram_timer = QTimer(self)
        self._ram_timer.timeout.connect(self._update_ram)
        self._ram_timer.start(5000)
        self._update_ram()

    # --- model lifecycle ------------------------------------------------
    def _load_model(self) -> None:
        if self._load_thread is not None and self._load_thread.isRunning():
            return
        self.status_label.setText("Loading model...")
        self.home_view.set_model_loading()
        worker = ModelLoader(self.settings)
        worker.loaded.connect(self._on_model_loaded)
        worker.failed.connect(self._on_model_failed)
        self._load_worker = worker
        self._load_thread = start_worker(worker)
        self._load_thread.finished.connect(self._on_load_finished)

    def _on_model_loaded(self, llm: LLM) -> None:
        self.llm = llm
        self.status_label.setText("Model ready")
        self.home_view.set_model_ready()
        self.profile_view.set_llm_ready(True)

    def _on_model_failed(self, message: str) -> None:
        self.llm = None
        self.status_label.setText("Model not loaded")
        self.home_view.set_model_error("Model not loaded")
        self.profile_view.set_llm_ready(False)
        QMessageBox.critical(
            self,
            "MockMate - model error",
            message + "\n\nOpen Settings to choose a different model file.",
        )

    def _on_load_finished(self) -> None:
        # sender() guard: a stale finished signal must not clear a newer load.
        if self.sender() is self._load_thread:
            self._load_thread = None
            self._load_worker = None

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if not dialog.exec():
            return
        old = self.settings
        self.settings = dialog.values()
        save_settings(self.settings)
        needs_reload = (
            self.settings["model_path"] != old["model_path"]
            or self.settings["n_ctx"] != old["n_ctx"]
            or self.settings["n_threads"] != old["n_threads"]
        )
        if needs_reload:
            self._reload_model()
        elif self.llm is not None:
            self.llm.temperature = self.settings["temperature"]
        self.status_label.setText("Settings saved")

    def _reload_model(self) -> None:
        loading = self._load_thread is not None and self._load_thread.isRunning()
        if self._job_thread is not None or loading:
            QMessageBox.information(
                self,
                "MockMate",
                "The model is still loading. Your settings are saved and will "
                "apply next time MockMate starts.",
            )
            return
        # Drop the old model before loading the new one: two 2 GB models at
        # once would not fit the 8 GB RAM budget. Clear every reference so
        # gc.collect() can actually free it.
        self.llm = None
        self.interviewer = None
        self.scorer = None
        self._pending_worker = None
        self.profile_view.set_llm_ready(False)
        gc.collect()
        self._load_model()

    # --- profiles --------------------------------------------------------
    def _refresh_profiles(self, preferred_id: int | None = None) -> None:
        profiles = memory.list_profiles()
        self.profiles = profiles
        valid_ids = {int(profile["id"]) for profile in profiles}
        target = preferred_id if preferred_id is not None else self.current_profile_id
        if target not in valid_ids:
            target = int(profiles[0]["id"]) if profiles else None
        self.current_profile_id = target
        self.home_view.set_profiles(profiles, target)
        self.profile_view.set_profiles(profiles, target)
        self._load_profile_view(target)

    def _load_profile_view(self, profile_id: int | None) -> None:
        if profile_id is None:
            self.profile_view.load_profile(
                None, "", {"resume": 0, "jd": 0}, {}, has_resume_text=False
            )
            self.profile_view.set_llm_ready(self.llm is not None)
            return
        snapshot = memory.get_profile_snapshot(profile_id)
        if snapshot is None:
            self.profile_view.load_profile(
                None, "", {"resume": 0, "jd": 0}, {}, has_resume_text=False
            )
            return
        self.profile_view.load_profile(
            snapshot["id"],
            snapshot["name"],
            snapshot["counts"],
            snapshot["facts"],
            has_resume_text=snapshot["has_resume_text"],
        )
        self.profile_view.set_llm_ready(self.llm is not None)

    def _select_profile(self, profile_id) -> None:
        target = int(profile_id) if profile_id is not None else None
        valid_ids = {int(profile["id"]) for profile in self.profiles}
        if target not in valid_ids:
            target = None
        self.current_profile_id = target
        self.home_view.set_profiles(self.profiles, target)
        self.profile_view.set_profiles(self.profiles, target)
        self._load_profile_view(target)
        self._refresh_home()

    def _show_profile(self) -> None:
        self._refresh_profiles(self.current_profile_id)
        self.stack.setCurrentWidget(self.profile_view)

    def _create_profile(self, name: str) -> None:
        try:
            profile_id = memory.create_profile(name)
        except ValueError as exc:
            self.profile_view.set_status(str(exc), error=True)
            return
        self._refresh_profiles(preferred_id=profile_id)
        self.profile_view.set_status("Profile created. Upload a resume or job description.")
        self._refresh_home()

    def _rename_profile(self, profile_id: int, name: str) -> None:
        try:
            memory.rename_profile(profile_id, name)
        except ValueError as exc:
            self.profile_view.set_status(str(exc), error=True)
            return
        self._refresh_profiles(preferred_id=profile_id)
        self.profile_view.set_status("Profile renamed.")
        self._refresh_home()

    def _delete_profile(self, profile_id: int) -> None:
        memory.delete_profile(profile_id)
        if self.current_profile_id == profile_id:
            self.current_profile_id = None
        self._refresh_profiles()
        self.profile_view.set_status("Profile deleted. Past sessions stay in History.")
        self._refresh_home()

    def _save_facts(self, profile_id: int, facts: dict) -> None:
        try:
            memory.save_structured_json(profile_id, facts)
        except ValueError as exc:
            self.profile_view.set_status(str(exc), error=True)
            return
        self.profile_view.set_status("Resume facts saved.")

    def _ingest_resume(self, profile_id: int, path: str) -> None:
        self._start_ingest(profile_id, "resume", path=path)

    def _ingest_jd_file(self, profile_id: int, path: str) -> None:
        self._start_ingest(profile_id, "jd", path=path)

    def _ingest_jd_text(self, profile_id: int, text: str) -> None:
        self._start_ingest(profile_id, "jd", text=text)

    def _start_ingest(
        self,
        profile_id: int,
        source: str,
        *,
        path: str | None = None,
        text: str | None = None,
    ) -> None:
        if memory.get_profile(profile_id) is None:
            self.profile_view.set_status("That profile no longer exists.", error=True)
            return
        if self._profile_thread is not None and self._profile_thread.isRunning():
            self.profile_view.set_status(
                "Please wait for the current document to finish processing.", error=True
            )
            return
        worker = ProfileIngestor(profile_id, source, path=path, text=text)
        worker.progress.connect(self._on_ingest_progress)
        worker.processed.connect(self._on_ingest_processed)
        worker.failed.connect(self._on_ingest_failed)
        self._profile_worker = worker
        self._profile_thread = start_worker(worker)
        self._profile_thread.finished.connect(self._on_profile_thread_finished)
        self.profile_view.set_busy(True, "Starting local text extraction...")

    def _on_ingest_progress(self, message: str) -> None:
        self.profile_view.set_busy(True, message)

    def _on_ingest_processed(self, info: dict) -> None:
        profile_id = int(info["profile_id"])
        source = str(info["source"])
        label = "Resume" if source == "resume" else "Job description"
        self.profile_view.set_status(f"{label} indexed: {info['chunks']} chunk(s).")
        if self.current_profile_id == profile_id:
            self._load_profile_view(profile_id)
        if source == "resume" and self.llm is not None:
            self._start_extract(profile_id)

    def _on_ingest_failed(self, message: str) -> None:
        self.profile_view.set_status(message, error=True)
        self.profile_view.set_busy(False)
        QMessageBox.warning(self, "MockMate - document error", message)

    def _on_profile_thread_finished(self) -> None:
        if self.sender() is self._profile_thread:
            self._profile_thread = None
            self._profile_worker = None
        self._sync_profile_busy()

    def _extract_facts(self, profile_id: int) -> None:
        self._start_extract(profile_id)

    def _start_extract(self, profile_id: int) -> None:
        if self.llm is None:
            self.profile_view.set_status(
                "The model is not loaded yet. Try again once it is ready.", error=True
            )
            return
        if self._struct_thread is not None and self._struct_thread.isRunning():
            return
        resume_text = memory.get_resume_text(profile_id)
        if not resume_text.strip():
            self.profile_view.set_status(
                "Upload a resume with readable text first.", error=True
            )
            return
        snapshot = memory.get_profile_snapshot(profile_id)
        digest = memory.text_fingerprint(resume_text)
        if (
            snapshot is not None
            and snapshot["facts"]
            and snapshot["facts_source_hash"] == digest
        ):
            if self.current_profile_id == profile_id:
                self.profile_view.set_facts(snapshot["facts"])
            self.profile_view.set_status(
                "Facts are already up to date for this resume. Upload a new resume to re-extract."
            )
            return
        worker = ResumeStructurer(self.llm, resume_text)
        worker.extracted.connect(
            lambda facts, pid=profile_id: self._on_facts_extracted(pid, facts)
        )
        worker.failed.connect(self._on_facts_failed)
        self._struct_worker = worker
        self._struct_thread = start_worker(worker)
        self._struct_thread.finished.connect(self._on_struct_thread_finished)
        self.profile_view.set_busy(
            True, "Extracting resume facts with the local model (this takes a bit)..."
        )

    def _on_facts_extracted(self, profile_id: int, facts: dict) -> None:
        try:
            memory.save_structured_json(profile_id, facts)
        except ValueError as exc:
            self.profile_view.set_status(str(exc), error=True)
            return
        memory.set_facts_source_hash(
            profile_id, memory.text_fingerprint(memory.get_resume_text(profile_id))
        )
        if self.current_profile_id == profile_id:
            self.profile_view.set_facts(facts)
        self.profile_view.set_status(
            "Resume facts extracted. Edit any field and click Save facts."
        )

    def _on_facts_failed(self, message: str) -> None:
        self.profile_view.set_status(message, error=True)
        QMessageBox.warning(self, "MockMate - resume extraction", message)

    def _on_struct_thread_finished(self) -> None:
        if self.sender() is self._struct_thread:
            self._struct_thread = None
            self._struct_worker = None
        self._sync_profile_busy()

    def _sync_profile_busy(self) -> None:
        busy = any(
            thread is not None and thread.isRunning()
            for thread in (self._profile_thread, self._struct_thread)
        )
        self.profile_view.set_busy(busy)

    # --- interview flow -------------------------------------------------
    def _on_start_requested(self, role: str, difficulty: str, count: int) -> None:
        self._begin_session(
            role,
            difficulty,
            count,
            focus_topics=memory.get_weakest_topics(
                3, profile_id=self.current_profile_id
            ),
            use_due_review=True,
            profile_id=self.current_profile_id,
        )

    def _on_practice_requested(self, topics: list[str]) -> None:
        focus = list(topics) or memory.get_weakest_topics(
            3, profile_id=self.current_profile_id
        )
        self._begin_session(
            self.role,
            self.difficulty,
            self.total_questions,
            focus_topics=focus,
            use_due_review=False,
            profile_id=self.session_profile_id,
        )

    def _begin_session(
        self,
        role: str,
        difficulty: str,
        count: int,
        *,
        focus_topics: list[str] | None = None,
        use_due_review: bool,
        profile_id: int | None = None,
    ) -> None:
        if self.llm is None:
            QMessageBox.warning(
                self, "MockMate", "The model is not loaded yet. Check Settings and try again."
            )
            return
        self.role = role
        self.difficulty = difficulty
        self.total_questions = count
        self.turn = 1
        self.results = []
        self.pending_follow_up = None
        self.current_question = ""
        self.is_follow_up = False
        self.review_of = None
        self.current_retrieved = []
        self.session_profile_id = profile_id
        self.focus_topics = list(focus_topics or [])
        self.due_questions = (
            memory.get_due_review_questions(1, profile_id=profile_id)
            if use_due_review
            else []
        )
        self.session_id = memory.start_session(role, difficulty, profile_id=profile_id)
        self.interviewer = Interviewer(
            self.llm,
            role=role,
            difficulty=difficulty,
            focus_topics=self.focus_topics,
            profile_id=profile_id,
        )
        self.scorer = Scorer(self.llm)
        self.interview_view.reset()
        self.interview_view.set_context(role, difficulty)
        self.interview_view.set_counter(self.turn, self.total_questions)
        self.stack.setCurrentWidget(self.interview_view)
        self._ask_question()

    def _ask_question(self) -> None:
        self.current_retrieved = []
        self.interview_view.clear_retrieved_chunks()
        if self.turn == 1 and self.due_questions:
            item = self.due_questions[0]
            self.due_questions = []
            self.current_question = str(item["question"])
            self.review_of = int(item["id"])
            self.is_follow_up = False
            self.interview_view.set_question(self.current_question)
            self.interview_view.set_busy(False)
            self.status_label.setText("Revisiting a question you scored low on.")
            return

        previous = self.pending_follow_up
        self.pending_follow_up = None
        self.is_follow_up = previous is not None
        self.review_of = None
        if previous is not None:
            source = "follow_up"
        elif self.turn == 1:
            source = "first"
        else:
            source = "next"

        self.interview_view.set_busy(True, "Writing your question…", clear_question=True)
        worker = QuestionStreamer(
            self.llm,
            self.interviewer,
            source,
            weak_topics=self.focus_topics if self.turn == 1 else None,
            previous=previous,
        )
        worker.chunk.connect(self.interview_view.append_question)
        worker.retrieved.connect(self._on_retrieved_chunks)
        worker.question_ready.connect(self._on_question_ready)
        worker.cancelled.connect(self._on_question_cancelled)
        worker.failed.connect(self._on_question_failed)
        self._launch(worker)

    def _on_retrieved_chunks(self, chunks: list) -> None:
        self.current_retrieved = list(chunks or [])
        error = (
            self.interviewer.last_retrieval_error
            if self.interviewer is not None
            else None
        )
        show = bool(self.settings.get("debug_retrieval", False))
        self.interview_view.set_retrieved_chunks(
            self.current_retrieved, error, visible=show
        )
        if error:
            self.status_label.setText(f"Context retrieval unavailable: {error}")

    def _on_question_ready(self, text: str) -> None:
        self.current_question = text
        self.interview_view.set_question(text)
        self.interview_view.set_busy(False)

    def _on_question_cancelled(self) -> None:
        self.interview_view.set_busy(False)
        self._abort_session("Question generation stopped.")

    def _on_question_failed(self, message: str) -> None:
        self.interview_view.set_busy(False)
        QMessageBox.critical(self, "MockMate - model error", message)
        self._abort_session("Question generation failed.")

    def _on_submit_answer(self, answer: str) -> None:
        if self.scorer is None:
            return
        self._answer_in_progress = answer
        self.interview_view.set_busy(True, "Grading your answer…")
        worker = AnswerScorer(
            self.scorer,
            role=self.role,
            difficulty=self.difficulty,
            question=self.current_question,
            answer=answer,
        )
        worker.graded.connect(self._on_answer_graded)
        worker.cancelled.connect(self._on_scoring_cancelled)
        worker.failed.connect(self._on_scoring_failed)
        self._launch(worker)

    def _on_answer_graded(self, result: dict) -> None:
        answer = self._answer_in_progress
        self._answer_in_progress = ""
        if self.session_id is None:
            return
        memory.save_exchange(
            session_id=self.session_id,
            question=self.current_question,
            answer=answer,
            result=result,
            is_follow_up=self.is_follow_up,
            review_of=self.review_of,
            profile_id=self.session_profile_id,
            retrieved_chunks=_compact_retrieved(self.current_retrieved),
        )
        self.results.append(
            {"question": self.current_question, "answer": answer, "result": result}
        )
        self.interviewer.remember(self.current_question, answer)
        short_answer = len(answer.split()) < config.FOLLOW_UP_MIN_WORDS
        self.pending_follow_up = (
            (self.current_question, answer) if short_answer and not self.is_follow_up else None
        )
        self.feedback_view.show_feedback(result)
        self.feedback_view.set_next_text(
            "See summary" if self.turn >= self.total_questions else "Next question"
        )
        self.stack.setCurrentWidget(self.feedback_view)

    def _on_scoring_cancelled(self) -> None:
        self.interview_view.set_busy(False)
        self.status_label.setText(
            "Grading stopped. Edit your answer and submit again, or skip."
        )

    def _on_scoring_failed(self, message: str) -> None:
        self.interview_view.set_busy(False)
        QMessageBox.warning(
            self,
            "MockMate - grading error",
            message + "\n\nYour answer is still in the box: try again or skip.",
        )

    def _on_next_turn(self) -> None:
        if self.turn >= self.total_questions:
            self._show_summary()
            return
        self.turn += 1
        self.interview_view.set_counter(self.turn, self.total_questions)
        self.interview_view.clear_answer()
        self.stack.setCurrentWidget(self.interview_view)
        self._ask_question()

    def _on_skip_question(self) -> None:
        if self.interviewer is not None:
            self.interviewer.remember(self.current_question, "(no answer)")
        self.pending_follow_up = None
        if self.turn >= self.total_questions:
            self._show_summary()
            return
        self.turn += 1
        self.interview_view.set_counter(self.turn, self.total_questions)
        self.interview_view.clear_answer()
        self._ask_question()

    def _stop_generation(self) -> None:
        if self._job_worker is not None:
            self._job_worker.cancel()
            self.status_label.setText("Stopping...")

    # --- job plumbing ----------------------------------------------------
    def _launch(self, worker) -> None:
        if self._job_thread is not None and not self._job_thread.isFinished():
            # The previous job already delivered its result; start this one
            # as soon as its thread has fully wound down.
            self._pending_worker = worker
            return
        thread = start_worker(worker)
        self._job_thread = thread
        self._job_worker = worker
        thread.finished.connect(self._on_job_finished)

    def _on_job_finished(self) -> None:
        # sender() guard: an old thread finishing late must not clear a new job.
        if self.sender() is self._job_thread:
            self._job_thread = None
            self._job_worker = None
            if self._pending_worker is not None:
                worker, self._pending_worker = self._pending_worker, None
                self._launch(worker)

    # --- summary and navigation -----------------------------------------
    def _session_average(self) -> float | None:
        if not self.results:
            return None
        return sum(entry["result"]["score"] for entry in self.results) / len(self.results)

    def _show_summary(self) -> None:
        average = self._session_average()
        session_id = self.session_id
        if session_id is not None:
            memory.finish_session(session_id, average)
        topics = memory.session_stats(session_id)["topics"] if session_id is not None else []
        self.summary_view.show_summary(average, self.results, topics)
        self.stack.setCurrentWidget(self.summary_view)
        self.session_id = None
        self._refresh_home()

    def _abort_session(self, message: str) -> None:
        if self.session_id is not None:
            memory.finish_session(self.session_id, self._session_average())
            self.session_id = None
        self.stack.setCurrentWidget(self.home_view)
        self._refresh_home()
        self.status_label.setText(message)

    def _go_home(self) -> None:
        self.stack.setCurrentWidget(self.home_view)
        self._refresh_home()

    def _show_history(self) -> None:
        self.history_view.reload()
        self.stack.setCurrentWidget(self.history_view)

    def _refresh_home(self) -> None:
        self.home_view.set_weak_topics(
            memory.get_weakest_topics(3, profile_id=self.current_profile_id)
        )
        self.home_view.set_recent_sessions(memory.get_recent_sessions(5))

    # --- system bits ------------------------------------------------------
    def _update_ram(self) -> None:
        used_gb = psutil.Process().memory_info().rss / (1024 ** 3)
        self.ram_label.setText(f"RAM: {used_gb:.2f} GB")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._job_worker is not None:
            self._job_worker.cancel()
        if self.session_id is not None:
            memory.finish_session(self.session_id, self._session_average())
            self.session_id = None
        running = [
            thread
            for thread in (
                self._job_thread,
                self._load_thread,
                self._profile_thread,
                self._struct_thread,
            )
            if thread is not None and thread.isRunning()
        ]
        if not running:
            event.accept()
            return
        # A QThread destroyed while running aborts the process, and llama.cpp
        # cannot be interrupted mid-load or mid-prompt-evaluation. Hide the
        # window and let the threads unwind before exiting.
        self.hide()
        for thread in running:
            thread.quit()
            if not thread.wait(5000):
                for pending in running:
                    pending.finished.connect(self._quit_when_threads_done)
                event.ignore()
                return
        event.accept()

    def _quit_when_threads_done(self) -> None:
        running = any(
            thread is not None and thread.isRunning()
            for thread in (
                self._job_thread,
                self._load_thread,
                self._profile_thread,
                self._struct_thread,
            )
        )
        if not running:
            QApplication.instance().quit()


def _compact_retrieved(chunks: list[dict]) -> list[dict]:
    """Store a small trace of the retrieved chunks with each answered question."""
    compact: list[dict] = []
    for chunk in chunks or []:
        excerpt = str(chunk.get("excerpt") or chunk.get("text") or "")
        if len(excerpt) > 400:
            excerpt = excerpt[:397].rstrip() + "..."
        compact.append(
            {
                "source": str(chunk.get("source", "")),
                "chunk_index": int(chunk.get("chunk_index", 0)),
                "score": round(float(chunk.get("score", 0.0)), 3),
                "excerpt": excerpt,
            }
        )
    return compact


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName("MockMate")
    app.setStyle("Fusion")
    styles.apply_palette(app)
    from PySide6.QtGui import QFont

    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(styles.DARK_QSS)
    window = MainWindow()
    window.show()
    return app.exec()
