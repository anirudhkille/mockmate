"""Feedback screen: score, meter, strengths, improvements, model answer."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import styles
from .widgets import ScoreMeter


class FeedbackView(QWidget):
    next_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 28)
        layout.setSpacing(18)

        score_row = QHBoxLayout()
        score_row.setSpacing(18)
        score_block = QVBoxLayout()
        score_block.setSpacing(6)
        number_row = QHBoxLayout()
        self.score_label = QLabel("-")
        self.score_label.setObjectName("ScoreNumber")
        out_of = QLabel("/ 10")
        out_of.setObjectName("Muted")
        number_row.addWidget(self.score_label)
        number_row.addWidget(out_of, 0, Qt.AlignmentFlag.AlignBottom)
        number_row.addStretch()
        self.meter = ScoreMeter()
        self.meter.setMaximumWidth(320)
        score_block.addLayout(number_row)
        score_block.addWidget(self.meter)
        score_row.addLayout(score_block, 1)
        self.topics_label = QLabel()
        self.topics_label.setObjectName("Muted")
        self.topics_label.setWordWrap(True)
        self.topics_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
        )
        score_row.addWidget(self.topics_label, 1)
        layout.addLayout(score_row)

        columns = QHBoxLayout()
        columns.setSpacing(24)
        strengths_col = QVBoxLayout()
        strengths_col.setSpacing(6)
        strengths_col.addWidget(_section_title("Strengths"))
        self.strengths_label = QLabel()
        self.strengths_label.setWordWrap(True)
        strengths_col.addWidget(self.strengths_label)
        improvements_col = QVBoxLayout()
        improvements_col.setSpacing(6)
        improvements_col.addWidget(_section_title("Improvements"))
        self.improvements_label = QLabel()
        self.improvements_label.setWordWrap(True)
        improvements_col.addWidget(self.improvements_label)
        columns.addLayout(strengths_col, 1)
        columns.addLayout(improvements_col, 1)
        layout.addLayout(columns)

        self.model_toggle = QToolButton()
        self.model_toggle.setText("▸  Model answer")
        self.model_toggle.setCheckable(True)
        self.model_toggle.toggled.connect(self._toggle_model_answer)
        layout.addWidget(self.model_toggle)

        self.model_answer_label = QLabel()
        self.model_answer_label.setWordWrap(True)
        self.model_answer_label.setObjectName("Muted")
        self.model_answer_label.hide()
        layout.addWidget(self.model_answer_label)

        layout.addStretch()

        button_row = QHBoxLayout()
        button_row.addStretch()
        self.next_button = QPushButton("Next question")
        self.next_button.setProperty("class", "primary")
        self.next_button.setMinimumHeight(40)
        self.next_button.clicked.connect(self.next_requested.emit)
        button_row.addWidget(self.next_button)
        layout.addLayout(button_row)

    def show_feedback(self, result: dict) -> None:
        score = int(result["score"])
        color = styles.score_color(score)
        self.score_label.setText(str(score))
        self.score_label.setStyleSheet(f"color: {color};")
        self.meter.set_score(score)
        self.strengths_label.setText(_bullets(result["strengths"]))
        self.improvements_label.setText(_bullets(result["improvements"]))
        self.model_answer_label.setText(result["model_answer"])
        self.topics_label.setText("Topics: " + ", ".join(result["topics"]))
        self.model_toggle.setChecked(False)

    def set_next_text(self, text: str) -> None:
        self.next_button.setText(text)

    def _toggle_model_answer(self, checked: bool) -> None:
        self.model_toggle.setText(
            ("▾  " if checked else "▸  ") + "Model answer"
        )
        self.model_answer_label.setVisible(checked)


def _section_title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("SectionTitle")
    return label


def _bullets(items: list[str]) -> str:
    return "\n".join(f"• {item}" for item in items)
