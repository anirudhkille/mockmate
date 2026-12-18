"""Interview screen: one question, a multi-line answer box, busy state."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import styles


class InterviewView(QWidget):
    submit_requested = Signal(str)
    skip_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._busy = False
        self._pulse_on = True
        self._build()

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
        self.submit_button = QPushButton("Submit answer")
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

    def _pulse(self) -> None:
        self._pulse_on = not self._pulse_on
        color = styles.ACCENT if self._pulse_on else styles.BORDER
        self.busy_dot.setStyleSheet(f"color: {color};")

    def _update_submit_state(self) -> None:
        self.submit_button.setEnabled(not self._busy and bool(self.answer()))

    def _submit(self) -> None:
        text = self.answer()
        if text:
            self.submit_requested.emit(text)
