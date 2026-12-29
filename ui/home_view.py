"""Home screen: choose the interview and see recent progress."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import config
from . import styles
from .widgets import ComboBox, TopicPills

ROLE_PRESETS = [
    "Software Engineer",
    "Backend Engineer",
    "Frontend Engineer",
    "Data Scientist",
    "ML Engineer",
    "DevOps Engineer",
    "Product Manager",
]


class HomeView(QWidget):
    start_requested = Signal(str, str, int)
    history_requested = Signal()
    settings_requested = Signal()
    profile_requested = Signal()
    profile_changed = Signal(object)  # int | None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 30, 36, 30)
        layout.setSpacing(20)

        header = QHBoxLayout()
        brand = QVBoxLayout()
        brand.setSpacing(2)
        title = QLabel("MockMate")
        title.setObjectName("Title")
        subtitle = QLabel("Offline interview practice that remembers what you miss.")
        subtitle.setObjectName("Subtitle")
        brand.addWidget(title)
        brand.addWidget(subtitle)
        header.addLayout(brand)
        header.addStretch()
        self.profile_button = QPushButton("Profile")
        self.profile_button.setProperty("class", "ghost")
        self.history_button = QPushButton("History")
        self.history_button.setProperty("class", "ghost")
        self.settings_button = QPushButton("Settings")
        self.settings_button.setProperty("class", "ghost")
        header.addWidget(self.profile_button)
        header.addWidget(self.history_button)
        header.addWidget(self.settings_button)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(20)
        body.addWidget(self._build_weak_card(), 2)
        body.addWidget(self._build_sessions_card(), 3)
        layout.addWidget(self._build_start_card())
        layout.addLayout(body, 1)

        self.history_button.clicked.connect(self.history_requested.emit)
        self.settings_button.clicked.connect(self.settings_requested.emit)
        self.profile_button.clicked.connect(self.profile_requested.emit)
        self.start_button.clicked.connect(self._emit_start)

    def _build_start_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)

        title = QLabel("Start a mock interview")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)

        form.addWidget(_field_label("Role"), 0, 0)
        form.addWidget(_field_label("Difficulty"), 0, 1)
        form.addWidget(_field_label("Questions"), 0, 2)
        self.role_combo = ComboBox()
        self.role_combo.setEditable(True)
        self.role_combo.addItems(ROLE_PRESETS)
        self.role_combo.setCurrentText(config.DEFAULT_ROLE)
        form.addWidget(self.role_combo, 1, 0)
        self.difficulty_combo = ComboBox()
        for label, value in (("Easy", "easy"), ("Medium", "medium"), ("Hard", "hard")):
            self.difficulty_combo.addItem(label, value)
        self.difficulty_combo.setCurrentIndex(1)
        form.addWidget(self.difficulty_combo, 1, 1)
        self.question_count = QSpinBox()
        self.question_count.setRange(3, 10)
        self.question_count.setValue(config.QUESTIONS_PER_SESSION)
        form.addWidget(self.question_count, 1, 2)
        form.addWidget(_field_label("Profile"), 2, 0)
        self.profile_combo = ComboBox()
        self.profile_combo.addItem("No profile (general)", None)
        self.profile_combo.setToolTip(
            "Profile whose resume and job description ground the interview questions."
        )
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        form.addWidget(self.profile_combo, 3, 0, 1, 2)
        form.setColumnStretch(0, 3)
        form.setColumnStretch(1, 2)
        form.setColumnStretch(2, 1)
        layout.addLayout(form)

        row = QHBoxLayout()
        row.setSpacing(14)
        self.start_button = QPushButton("Start interview")
        self.start_button.setProperty("class", "primary")
        self.start_button.setMinimumHeight(44)
        self.start_button.setEnabled(False)
        self.model_status = QLabel("Loading model...")
        self.model_status.setObjectName("Muted")
        row.addWidget(self.start_button)
        row.addWidget(self.model_status, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        layout.addLayout(row)

        privacy = QLabel("Runs locally. Nothing leaves your machine.")
        privacy.setObjectName("Muted")
        layout.addWidget(privacy)
        return card

    def _build_weak_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(8)

        title = QLabel("Weak topics")
        title.setObjectName("SectionTitle")
        caption = QLabel("From past answers, weakest first.")
        caption.setObjectName("Muted")
        self.topic_pills = TopicPills(
            "Nothing yet. Finish an interview and weak topics appear here."
        )
        layout.addWidget(title)
        layout.addWidget(caption)
        layout.addWidget(self.topic_pills)
        layout.addStretch()
        return card

    def _build_sessions_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(8)

        title = QLabel("Recent sessions")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        self.sessions_table = QTableWidget(0, 5)
        self.sessions_table.setHorizontalHeaderLabels(
            ["Role", "Profile", "Level", "Avg", "Date"]
        )
        self.sessions_table.verticalHeader().setVisible(False)
        self.sessions_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sessions_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.sessions_table.setAlternatingRowColors(True)
        self.sessions_table.setShowGrid(False)
        header = self.sessions_table.horizontalHeader()
        header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.sessions_table, 1)

        self.sessions_hint = QLabel("Your finished interviews will appear here.")
        self.sessions_hint.setObjectName("Muted")
        self.sessions_hint.setWordWrap(True)
        layout.addWidget(self.sessions_hint)
        return card

    # --- state from MainWindow -----------------------------------------
    def set_model_loading(self, message: str = "Loading model...") -> None:
        self.start_button.setEnabled(False)
        self.model_status.setText(message)
        self.model_status.setStyleSheet(f"color: {styles.MUTED};")

    def set_model_ready(self) -> None:
        self.start_button.setEnabled(True)
        self.model_status.setText("● Model ready")
        self.model_status.setStyleSheet(f"color: {styles.SUCCESS};")

    def set_model_error(self, message: str) -> None:
        self.start_button.setEnabled(False)
        self.model_status.setText(message)
        self.model_status.setStyleSheet(f"color: {styles.DANGER};")

    def set_weak_topics(self, topics: list[str]) -> None:
        self.topic_pills.set_topics(topics)

    def set_recent_sessions(self, sessions) -> None:
        has_sessions = bool(sessions)
        self.sessions_table.setVisible(has_sessions)
        self.sessions_hint.setVisible(not has_sessions)
        self.sessions_table.setRowCount(len(sessions))
        for row, session in enumerate(sessions):
            average = f"{session['avg_score']:.1f}" if session["avg_score"] is not None else "-"
            values = (
                str(session["role"]),
                str(session["profile_name"] or "-"),
                str(session["difficulty"]).title(),
                average,
                str(session["started_at"])[:10],
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (2, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.sessions_table.setItem(row, column, item)

    def set_profiles(self, profiles, current_id: int | None) -> None:
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem("No profile (general)", None)
        for profile in profiles:
            self.profile_combo.addItem(str(profile["name"]), int(profile["id"]))
        index = self.profile_combo.findData(current_id)
        self.profile_combo.setCurrentIndex(index if index >= 0 else 0)
        self.profile_combo.blockSignals(False)

    def _on_profile_changed(self, index: int) -> None:
        if index >= 0:
            self.profile_changed.emit(self.profile_combo.itemData(index))

    def _emit_start(self) -> None:
        role = self.role_combo.currentText().strip() or config.DEFAULT_ROLE
        difficulty = str(self.difficulty_combo.currentData())
        self.start_requested.emit(role, difficulty, self.question_count.value())


def _field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("FieldLabel")
    return label
