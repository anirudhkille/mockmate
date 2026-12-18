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
from interviewer import Interviewer
from llm import LLM
from scorer import Scorer
from . import styles
from .feedback_view import FeedbackView
from .history_view import HistoryView
from .home_view import HomeView
from .interview_view import InterviewView
from .settings import load_settings, save_settings
from .settings_dialog import SettingsDialog
from .summary_view import SummaryView
from .workers import AnswerScorer, ModelLoader, QuestionStreamer, start_worker


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MockMate - offline interview coach")
        self.resize(1080, 760)
        self.setMinimumSize(920, 640)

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
        self._refresh_home()
        self._load_model()

    # --- construction ---------------------------------------------------
    def _build_ui(self) -> None:
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.home_view = HomeView()
        self.interview_view = InterviewView()
        self.feedback_view = FeedbackView()
        self.summary_view = SummaryView()
        self.history_view = HistoryView()
        for view in (
            self.home_view,
            self.interview_view,
            self.feedback_view,
            self.summary_view,
            self.history_view,
        ):
            self.stack.addWidget(view)
        self.stack.setCurrentWidget(self.home_view)

    def _connect_signals(self) -> None:
        self.home_view.start_requested.connect(self._on_start_requested)
        self.home_view.history_requested.connect(self._show_history)
        self.home_view.settings_requested.connect(self._open_settings)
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
        self._ram_timer.start(2000)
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

    def _on_model_failed(self, message: str) -> None:
        self.llm = None
        self.status_label.setText("Model not loaded")
        self.home_view.set_model_error("Model not loaded")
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
        gc.collect()
        self._load_model()

    # --- interview flow -------------------------------------------------
    def _on_start_requested(self, role: str, difficulty: str, count: int) -> None:
        self._begin_session(
            role,
            difficulty,
            count,
            focus_topics=memory.get_weakest_topics(3),
            use_due_review=True,
        )

    def _on_practice_requested(self, topics: list[str]) -> None:
        focus = list(topics) or memory.get_weakest_topics(3)
        self._begin_session(
            self.role,
            self.difficulty,
            self.total_questions,
            focus_topics=focus,
            use_due_review=False,
        )

    def _begin_session(
        self,
        role: str,
        difficulty: str,
        count: int,
        *,
        focus_topics: list[str] | None = None,
        use_due_review: bool,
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
        self.focus_topics = list(focus_topics or [])
        self.due_questions = memory.get_due_review_questions(1) if use_due_review else []
        self.session_id = memory.start_session(role, difficulty)
        self.interviewer = Interviewer(
            self.llm, role=role, difficulty=difficulty, focus_topics=self.focus_topics
        )
        self.scorer = Scorer(self.llm)
        self.interview_view.reset()
        self.interview_view.set_context(role, difficulty)
        self.interview_view.set_counter(self.turn, self.total_questions)
        self.stack.setCurrentWidget(self.interview_view)
        self._ask_question()

    def _ask_question(self) -> None:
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
        worker.question_ready.connect(self._on_question_ready)
        worker.cancelled.connect(self._on_question_cancelled)
        worker.failed.connect(self._on_question_failed)
        self._launch(worker)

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
        self.home_view.set_weak_topics(memory.get_weakest_topics(3))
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
            for thread in (self._job_thread, self._load_thread)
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
            for thread in (self._job_thread, self._load_thread)
        )
        if not running:
            QApplication.instance().quit()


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
