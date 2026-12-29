"""Interview screen: one question, a multi-line answer box, busy state."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import styles
from .widgets import BusyTicker


class InterviewView(QWidget):
    submit_requested = Signal(str)
    skip_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._busy = False
        self._pulse_on = True
        self._ticker = BusyTicker(lambda text: self.busy_label.setText(text), self)
        self._build()
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._submit)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self._submit)
        QShortcut(QKeySequence("Esc"), self, activated=self._on_escape)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 28)
        layout.setSpacing(16)

        header = QHBoxLayout()
        self.context_label = QLabel()
        self.context_label.setObjectName("Muted")
        self.counter_label = QLabel()
        self.counter_label.setObjectName("Counter")
        header.addWidget(self.context_label)
        header.addStretch()
        header.addWidget(self.counter_label)
        layout.addLayout(header)

        question_panel = QFrame()
        question_panel.setObjectName("QuestionPanel")
        panel_layout = QVBoxLayout(question_panel)
        panel_layout.setContentsMargins(24, 20, 24, 20)
        self.question_label = QLabel("")
        self.question_label.setObjectName("Question")
        self.question_label.setWordWrap(True)
        self.question_label.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        self.question_label.setMinimumHeight(90)
        panel_layout.addWidget(self.question_label)
        layout.addWidget(question_panel)

        self.debug_panel = QTextBrowser()
        self.debug_panel.setObjectName("DebugContext")
        self.debug_panel.setOpenExternalLinks(False)
        self.debug_panel.setMaximumHeight(150)
        self.debug_panel.hide()
        layout.addWidget(self.debug_panel)

        busy_row = QHBoxLayout()
        busy_row.setSpacing(8)
        self.busy_dot = QLabel("●")
        self.busy_dot.setObjectName("BusyDot")
        self.busy_label = QLabel("")
        self.busy_label.setObjectName("Muted")
        busy_row.addWidget(self.busy_dot)
        busy_row.addWidget(self.busy_label)
        busy_row.addStretch()
        layout.addLayout(busy_row)

        self.answer_edit = QTextEdit()
        self.answer_edit.setPlaceholderText(
            "Type your answer. Concrete examples and trade-offs score better than buzzwords."
        )
        self.answer_edit.setMinimumHeight(180)
        layout.addWidget(self.answer_edit, 1)

        buttons = QHBoxLayout()
        self.stop_button = QPushButton("Stop")
        self.stop_button.setProperty("class", "danger")
        self.stop_button.hide()
        self.skip_button = QPushButton("Skip")
        self.skip_button.setProperty("class", "ghost")
        self.submit_button = QPushButton("Submit answer  (Ctrl+Enter)")
        self.submit_button.setProperty("class", "primary")
        self.submit_button.setMinimumHeight(40)
        self.submit_button.setEnabled(False)
        buttons.addWidget(self.stop_button)
        buttons.addStretch()
        buttons.addWidget(self.skip_button)
        buttons.addWidget(self.submit_button)
        layout.addLayout(buttons)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(600)
        self._pulse_timer.timeout.connect(self._pulse)

        self.submit_button.clicked.connect(self._submit)
        self.skip_button.clicked.connect(self.skip_requested.emit)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        self.answer_edit.textChanged.connect(self._update_submit_state)

        self.set_busy(False)

    # --- state used by MainWindow --------------------------------------
    def set_context(self, role: str, difficulty: str) -> None:
        self.context_label.setText(f"{role}  /  {difficulty.title()}")

    def set_counter(self, number: int, total: int) -> None:
        self.counter_label.setText(f"Question {number} of {total}")

    def reset(self) -> None:
        self.question_label.clear()
        self.answer_edit.clear()
        self.clear_retrieved_chunks()
        self.set_busy(False)

    def set_question(self, text: str) -> None:
        self.question_label.setText(text)

    def append_question(self, chunk: str) -> None:
        self.question_label.setText(self.question_label.text() + chunk)

    def clear_answer(self) -> None:
        self.answer_edit.clear()

    def answer(self) -> str:
        return self.answer_edit.toPlainText().strip()

    def set_busy(self, busy: bool, message: str = "", *, clear_question: bool = False) -> None:
        self._busy = busy
        if clear_question:
            self.question_label.clear()
        if busy and message:
            self._ticker.set_message(message)
        else:
            self._ticker.stop()
            self.busy_label.setText(message)
        self.busy_label.setVisible(busy and bool(message))
        self.busy_dot.setVisible(busy)
        if busy:
            self._pulse_on = True
            self.busy_dot.setStyleSheet(f"color: {styles.ACCENT};")
            self._pulse_timer.start()
        else:
            self._pulse_timer.stop()
        self.answer_edit.setEnabled(not busy)
        self.skip_button.setEnabled(not busy)
        self.stop_button.setVisible(busy)
        self._update_submit_state()
        if not busy:
            self.answer_edit.setFocus()

    def set_retrieved_chunks(
        self,
        chunks: list[dict],
        error: str | None = None,
        *,
        visible: bool = True,
    ) -> None:
        """Debug panel: show which resume/JD chunks grounded this question."""
        if not visible or (not chunks and not error):
            self.clear_retrieved_chunks()
            return
        parts: list[str] = [
            f"<p style='color:{styles.ACCENT}; font-weight:600;'>Retrieved context "
            "(debug)</p>"
        ]
        for chunk in chunks:
            source = "Resume" if chunk.get("source") == "resume" else "Job description"
            index = int(chunk.get("chunk_index", 0)) + 1
            score = float(chunk.get("score", 0.0))
            excerpt = str(chunk.get("excerpt") or chunk.get("text") or "")
            if len(excerpt) > 600:
                excerpt = excerpt[:597].rstrip() + "..."
            parts.append(
                "<p><b>[{source} &middot; chunk {index}]</b> "
                "<span style='color:{muted};'>similarity {score:.2f}</span><br>"
                "{excerpt}</p>".format(
                    source=html.escape(source),
                    index=index,
                    muted=styles.MUTED,
                    score=score,
                    excerpt=html.escape(excerpt).replace("\n", "<br>"),
                )
            )
        if error:
            parts.append(
                "<p style='color:{color};'>Retrieval problem: {message}</p>".format(
                    color=styles.WARNING, message=html.escape(error)
                )
            )
        self.debug_panel.setHtml("".join(parts))
        self.debug_panel.show()

    def clear_retrieved_chunks(self) -> None:
        self.debug_panel.clear()
        self.debug_panel.hide()

    def _pulse(self) -> None:
        self._pulse_on = not self._pulse_on
        color = styles.ACCENT if self._pulse_on else styles.BORDER
        self.busy_dot.setStyleSheet(f"color: {color};")

    def _update_submit_state(self) -> None:
        self.submit_button.setEnabled(not self._busy and bool(self.answer()))

    def _submit(self) -> None:
        if not self._busy and self.submit_button.isEnabled():
            self.submit_requested.emit(self.answer())

    def _on_escape(self) -> None:
        if self._busy and self.stop_button.isVisible():
            self.stop_requested.emit()
