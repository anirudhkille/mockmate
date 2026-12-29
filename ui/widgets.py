"""Small reusable widgets shared by the MockMate screens."""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QObject, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import styles


class BusyTicker(QObject):
    """Shows a busy message with the seconds it has been running.

    Re-sending a new message keeps the original start time, so progress
    steps within one job don't reset the clock.
    """

    def __init__(self, render: Callable[[str], None], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._render = render
        self._message = ""
        self._started = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    def set_message(self, message: str) -> None:
        if not self._timer.isActive():
            self._started = time.monotonic()
        self._message = message
        self._timer.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()
        self._message = ""

    def _tick(self) -> None:
        elapsed = int(time.monotonic() - self._started)
        suffix = f" · {elapsed}s" if elapsed >= 1 else ""
        self._render(f"{self._message}{suffix}")


class ComboBox(QComboBox):
    """QComboBox with a crisp hand-drawn chevron instead of a native arrow.

    The native arrow cannot be styled without image assets, so the QSS
    suppresses it and this paintEvent draws the indicator with a pen.
    """

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = styles.ACCENT if self.underMouse() else styles.MUTED
        pen = QPen(QColor(color), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 18
        cy = self.height() / 2
        painter.drawLine(QPointF(cx - 4.5, cy - 2.5), QPointF(cx, cy + 2))
        painter.drawLine(QPointF(cx, cy + 2), QPointF(cx + 4.5, cy - 2.5))
        painter.end()


class ScoreMeter(QWidget):
    """Ten segments that fill up with the score - the app's score signature."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segments: list[QFrame] = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for _ in range(10):
            segment = QFrame()
            segment.setFixedHeight(8)
            segment.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            self._segments.append(segment)
            layout.addWidget(segment)
        self.set_score(0)

    def set_score(self, score: int) -> None:
        color = styles.score_color(score)
        for index, segment in enumerate(self._segments, start=1):
            background = color if index <= score else styles.BORDER
            segment.setStyleSheet(
                f"QFrame {{ background-color: {background}; border-radius: 4px; }}"
            )


class TopicPills(QWidget):
    """A short vertical list of topic chips, with an empty-state line."""

    def __init__(
        self,
        empty_text: str = "Nothing here yet.",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._empty_text = empty_text
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self.set_topics([])

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text

    def set_topics(self, topics: list[str]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        if topics:
            for topic in topics:
                chip = QLabel(topic)
                chip.setObjectName("TopicPill")
                self._layout.addWidget(chip, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            empty = QLabel(self._empty_text)
            empty.setObjectName("Muted")
            empty.setWordWrap(True)
            self._layout.addWidget(empty)
