"""Summary screen: overall score, per-question scores, weakest topics."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import styles
from .widgets import ScoreMeter, TopicPills


class SummaryView(QWidget):
    practice_requested = Signal(list)
    home_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._topics: list[str] = []
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 28)
        layout.setSpacing(14)

        title = QLabel("Session complete")
        title.setObjectName("Title")
        layout.addWidget(title)

        score_row = QHBoxLayout()
        score_row.setSpacing(18)
        self.average_label = QLabel("-")
        self.average_label.setObjectName("BigScore")
        meter_block = QVBoxLayout()
        meter_block.setSpacing(6)
        caption = QLabel("average score")
        caption.setObjectName("Muted")
        self.average_meter = ScoreMeter()
        self.average_meter.setMaximumWidth(320)
        meter_block.addWidget(caption)
        meter_block.addWidget(self.average_meter)
        score_row.addWidget(self.average_label, 0, Qt.AlignmentFlag.AlignTop)
        score_row.addLayout(meter_block, 1)
        score_row.addStretch()
        layout.addLayout(score_row)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", "Question", "Score"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        weakest_title = QLabel("Weakest topics this session")
        weakest_title.setObjectName("SectionTitle")
        self.topic_pills = TopicPills("No graded topics this session.")
        layout.addWidget(weakest_title)
        layout.addWidget(self.topic_pills)

        buttons = QHBoxLayout()
        home = QPushButton("Back to home")
        home.setProperty("class", "ghost")
        home.clicked.connect(self.home_requested.emit)
        self.practice_button = QPushButton("Practice weak topics")
        self.practice_button.setProperty("class", "primary")
        self.practice_button.setMinimumHeight(40)
        self.practice_button.clicked.connect(self._practice)
        buttons.addWidget(home)
        buttons.addStretch()
        buttons.addWidget(self.practice_button)
        layout.addLayout(buttons)

    def show_summary(self, average: float | None, results: list[dict], topics) -> None:
        if average is None:
            self.average_label.setText("-")
            self.average_label.setStyleSheet(f"color: {styles.MUTED};")
            self.average_meter.set_score(0)
        else:
            self.average_label.setText(f"{average:.1f}")
            color = styles.score_color(int(round(average)))
            self.average_label.setStyleSheet(f"color: {color};")
            self.average_meter.set_score(int(round(average)))

        self.table.setRowCount(len(results))
        for row, entry in enumerate(results):
            score = int(entry["result"]["score"])
            question = str(entry["question"])
            if len(question) > 90:
                question = question[:87] + "..."
            values = (str(row + 1), question, f"{score}/10")
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column != 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if column == 2:
                    item.setForeground(QBrush(QColor(styles.score_color(score))))
                self.table.setItem(row, column, item)

        weakest = list(topics)[:5]
        self._topics = [name for name, _score in weakest[:3]]
        self.topic_pills.set_topics(
            [f"{name} {score:.1f}" for name, score in weakest]
        )
        self.practice_button.setEnabled(bool(self._topics))

    def _practice(self) -> None:
        self.practice_requested.emit(self._topics)
