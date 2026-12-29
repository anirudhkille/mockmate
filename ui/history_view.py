"""History screen: past sessions and the details of the selected one."""
from __future__ import annotations

import html
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

import memory
from . import styles


class HistoryView(QWidget):
    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._details_cache: dict[int, str] = {}
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(14)

        header = QHBoxLayout()
        back = QPushButton("← Back")
        back.clicked.connect(self.back_requested.emit)
        title = QLabel("History")
        title.setObjectName("Title")
        header.addWidget(back)
        header.addSpacing(8)
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Date", "Role", "Profile", "Level", "Avg"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        header_view = self.table.horizontalHeader()
        header_view.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column in (0, 2, 3, 4):
            header_view.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._show_details)

        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(False)
        self.details.setPlaceholderText("Select a session to see its questions and feedback.")

        splitter.addWidget(self.table)
        splitter.addWidget(self.details)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

    def reload(self) -> None:
        self._details_cache.clear()
        sessions = memory.get_recent_sessions(50)
        self.table.blockSignals(True)
        self.table.setRowCount(len(sessions))
        for row, session in enumerate(sessions):
            average = f"{session['avg_score']:.1f}" if session["avg_score"] is not None else "-"
            date = str(session["started_at"])[:16].replace("T", " ")
            values = (
                date,
                str(session["role"]),
                str(session["profile_name"] or "-"),
                str(session["difficulty"]).title(),
                average,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, int(session["id"]))
                if column == 4 and session["avg_score"] is not None:
                    item.setForeground(
                        QBrush(
                            QColor(
                                styles.score_color(int(round(session["avg_score"])))
                            )
                        )
                    )
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self.table.clearSelection()
        self.details.clear()
        if sessions:
            self.table.selectRow(0)
        else:
            self.details.setHtml("<p>No sessions saved yet.</p>")

    def _show_details(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        if item is None:
            return
        session_id = item.data(Qt.ItemDataRole.UserRole)
        if session_id is None:
            return
        key = int(session_id)
        if key not in self._details_cache:
            rows = memory.get_session_details(key)
            self._details_cache[key] = _details_html(rows)
        self.details.setHtml(self._details_cache[key])


def _details_html(rows) -> str:
    if not rows:
        return "<p>Nothing saved for this session.</p>"
    parts: list[str] = []
    index = 0
    for row in rows:
        if row["score"] is None:
            continue
        index += 1
        color = styles.score_color(int(row["score"]))
        topic = html.escape(str(row["topic"] or "general"))
        parts.append(
            (
                "<h3>Q{index} &middot; <span style=\"color:{color}\">{score}/10</span>"
                " <span style=\"color:{muted}; font-weight:400\">&middot; {topic}</span></h3>"
            ).format(
                index=index,
                color=color,
                score=row["score"],
                muted=styles.MUTED,
                topic=topic,
            )
        )
        parts.append("<p><b>Question:</b> {}</p>".format(html.escape(str(row["question"]))))
        parts.append(
            "<p><b>Your answer:</b> {}</p>".format(
                html.escape(str(row["answer"] or "(skipped)"))
            )
        )
        parts.append(
            "<p><b>Strengths:</b></p><ul>{}</ul>".format(
                _bullets_html(_load_list(row["strengths"]))
            )
        )
        parts.append(
            "<p><b>Improvements:</b></p><ul>{}</ul>".format(
                _bullets_html(_load_list(row["improvements"]))
            )
        )
        parts.append(
            "<p><b>Model answer:</b> {}</p>{}<hr>".format(
                html.escape(str(row["model_answer"] or "")),
                _retrieved_html(row["retrieved_chunks"]),
            )
        )
    return "".join(parts) or "<p>Nothing graded for this session.</p>"


def _retrieved_html(raw) -> str:
    if not raw:
        return ""
    try:
        chunks = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return ""
    if not isinstance(chunks, list) or not chunks:
        return ""
    items: list[str] = []
    for chunk in chunks[:5]:
        if not isinstance(chunk, dict):
            continue
        source = "Resume" if chunk.get("source") == "resume" else "Job description"
        excerpt = str(chunk.get("excerpt") or chunk.get("text") or "")
        if len(excerpt) > 240:
            excerpt = excerpt[:237].rstrip() + "..."
        items.append(
            "<li><i>{source}</i>: {excerpt}</li>".format(
                source=html.escape(source), excerpt=html.escape(excerpt)
            )
        )
    if not items:
        return ""
    return (
        "<p><b>Retrieved context (debug):</b></p><ul>{}</ul>".format("".join(items))
    )


def _load_list(raw) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _bullets_html(items: list[str]) -> str:
    return "".join("<li>{}</li>".format(html.escape(item)) for item in items)
