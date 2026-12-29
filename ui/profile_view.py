"""Profile screen: manage profiles, upload resume/JD and edit structured facts."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import styles
from .widgets import BusyTicker, ComboBox

_DOC_FILTER = "Documents (*.pdf *.docx *.txt);;All files (*)"


class ProfileView(QWidget):
    back_requested = Signal()
    profile_switch_requested = Signal(object)  # int | None
    profile_create_requested = Signal(str)
    profile_rename_requested = Signal(int, str)
    profile_delete_requested = Signal(int)
    resume_requested = Signal(int, str)
    jd_file_requested = Signal(int, str)
    jd_text_requested = Signal(int, str)
    extract_requested = Signal(int)
    save_facts_requested = Signal(int, dict)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile_id: int | None = None
        self._profile_name = ""
        self._has_resume_text = False
        self._llm_ready = False
        self._busy = False
        self._action_buttons: list[QPushButton] = []
        self._ticker = BusyTicker(self._show_status, self)
        self._build()

    # --- construction ---------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(14)

        header = QHBoxLayout()
        back = QPushButton("← Back")
        back.setProperty("class", "ghost")
        back.clicked.connect(self.back_requested.emit)
        title = QLabel("Profile")
        title.setObjectName("Title")
        header.addWidget(back)
        header.addSpacing(8)
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        switcher = QHBoxLayout()
        switcher.setSpacing(10)
        label = QLabel("Profile")
        label.setObjectName("FieldLabel")
        self.profile_combo = ComboBox()
        self.profile_combo.setMinimumWidth(260)
        self.profile_combo.currentIndexChanged.connect(self._on_combo_changed)
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self._on_new)
        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self._on_rename)
        self.delete_button = QPushButton("Delete")
        self.delete_button.setProperty("class", "danger")
        self.delete_button.clicked.connect(self._on_delete)
        switcher.addWidget(label)
        switcher.addWidget(self.profile_combo)
        switcher.addWidget(self.new_button)
        switcher.addWidget(self.rename_button)
        switcher.addWidget(self.delete_button)
        switcher.addStretch()
        layout.addLayout(switcher)

        hint = QLabel(
            "Each profile stores its own resume, job description, indexed chunks and "
            "weak-topic history. Everything is processed locally."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self._build_documents_card(), 1)
        columns.addWidget(self._build_facts_card(), 1)
        layout.addLayout(columns, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(120)
        self.progress.hide()
        self.status_label = QLabel("")
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.progress)
        footer.addWidget(self.status_label, 1)
        layout.addLayout(footer)

        self._action_buttons = [
            b
            for b in self.findChildren(QPushButton)
            if b not in (back, self.new_button, self.rename_button, self.delete_button)
        ]

    def _build_documents_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        title = QLabel("Documents")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        self.chunks_label = QLabel("No documents indexed yet.")
        self.chunks_label.setObjectName("Muted")
        self.chunks_label.setWordWrap(True)
        layout.addWidget(self.chunks_label)

        resume_title = QLabel("Resume")
        resume_title.setObjectName("FieldLabel")
        layout.addWidget(resume_title)
        resume_row = QHBoxLayout()
        self.resume_button = QPushButton("Upload resume…")
        self.resume_button.clicked.connect(self._on_upload_resume)
        resume_hint = QLabel("PDF, DOCX or TXT")
        resume_hint.setObjectName("Muted")
        resume_row.addWidget(self.resume_button)
        resume_row.addWidget(resume_hint)
        resume_row.addStretch()
        layout.addLayout(resume_row)

        jd_title = QLabel("Job description")
        jd_title.setObjectName("FieldLabel")
        layout.addWidget(jd_title)
        jd_row = QHBoxLayout()
        self.jd_button = QPushButton("Upload job description…")
        self.jd_button.clicked.connect(self._on_upload_jd)
        jd_hint = QLabel("PDF, DOCX or TXT")
        jd_hint.setObjectName("Muted")
        jd_row.addWidget(self.jd_button)
        jd_row.addWidget(jd_hint)
        jd_row.addStretch()
        layout.addLayout(jd_row)

        paste_hint = QLabel("Or paste the job description here:")
        paste_hint.setObjectName("Muted")
        layout.addWidget(paste_hint)
        self.jd_text_edit = QPlainTextEdit()
        self.jd_text_edit.setPlaceholderText(
            "Paste the job description text, then click 'Use pasted text'."
        )
        self.jd_text_edit.setMinimumHeight(150)
        layout.addWidget(self.jd_text_edit, 1)
        paste_row = QHBoxLayout()
        paste_row.addStretch()
        self.paste_button = QPushButton("Use pasted text")
        self.paste_button.clicked.connect(self._on_use_pasted)
        paste_row.addWidget(self.paste_button)
        layout.addLayout(paste_row)
        return card

    def _build_facts_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        title = QLabel("Resume facts")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        caption = QLabel(
            "Extracted locally with the LLM as JSON. Edit any field and save."
        )
        caption.setObjectName("Muted")
        caption.setWordWrap(True)
        layout.addWidget(caption)

        layout.addWidget(_field_label("Skills (one per line)"))
        self.skills_edit = QPlainTextEdit()
        self.skills_edit.setPlaceholderText("Python\nSQL\nSystem design")
        self.skills_edit.setMinimumHeight(78)
        layout.addWidget(self.skills_edit)

        layout.addWidget(_field_label("Projects (one per line)"))
        self.projects_edit = QPlainTextEdit()
        self.projects_edit.setPlaceholderText("Payments API: built ...")
        self.projects_edit.setMinimumHeight(86)
        layout.addWidget(self.projects_edit)

        layout.addWidget(_field_label("Companies (one per line)"))
        self.companies_edit = QPlainTextEdit()
        self.companies_edit.setPlaceholderText("Acme Corp")
        self.companies_edit.setMinimumHeight(64)
        layout.addWidget(self.companies_edit)

        years_row = QHBoxLayout()
        years_label = _field_label("Years of experience")
        self.years_spin = QDoubleSpinBox()
        self.years_spin.setRange(0.0, 60.0)
        self.years_spin.setDecimals(1)
        self.years_spin.setSingleStep(0.5)
        self.years_spin.setSuffix(" years")
        self.years_spin.setMaximumWidth(140)
        years_row.addWidget(years_label)
        years_row.addStretch()
        years_row.addWidget(self.years_spin)
        layout.addLayout(years_row)

        actions = QHBoxLayout()
        self.extract_button = QPushButton("Extract facts with AI")
        self.extract_button.setToolTip(
            "Runs the local LLM on the stored resume text to refresh these fields."
        )
        self.extract_button.clicked.connect(self._on_extract)
        self.save_button = QPushButton("Save facts")
        self.save_button.setProperty("class", "primary")
        self.save_button.clicked.connect(self._on_save_facts)
        actions.addWidget(self.extract_button)
        actions.addStretch()
        actions.addWidget(self.save_button)
        layout.addLayout(actions)
        return card

    # --- state from MainWindow -----------------------------------------
    def set_profiles(self, profiles, current_id: int | None) -> None:
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        for profile in profiles:
            self.profile_combo.addItem(str(profile["name"]), int(profile["id"]))
        if not profiles:
            self.profile_combo.addItem("No profiles yet", None)
            self.profile_combo.setEnabled(False)
        else:
            self.profile_combo.setEnabled(True)
            index = self.profile_combo.findData(current_id)
            self.profile_combo.setCurrentIndex(index if index >= 0 else 0)
        self.profile_combo.blockSignals(False)
        has_profile = current_id is not None
        self.rename_button.setEnabled(has_profile and not self._busy)
        self.delete_button.setEnabled(has_profile and not self._busy)
        self._refresh_actions()

    def load_profile(
        self,
        profile_id: int | None,
        name: str,
        counts: dict,
        facts: dict,
        *,
        has_resume_text: bool = False,
    ) -> None:
        switched = profile_id != self._profile_id
        self._profile_id = profile_id
        self._profile_name = name
        self._has_resume_text = bool(has_resume_text)
        if switched:
            self.jd_text_edit.clear()
        resume_count = int(counts.get("resume", 0))
        jd_count = int(counts.get("jd", 0))
        if profile_id is None:
            self.chunks_label.setText("Create a profile to add a resume and job description.")
        elif resume_count == 0 and jd_count == 0:
            self.chunks_label.setText("No documents indexed yet for this profile.")
        else:
            self.chunks_label.setText(
                f"Indexed chunks — Resume: {resume_count} · Job description: {jd_count}"
            )
        self.set_facts(facts)
        self._refresh_actions()

    def set_facts(self, facts: dict) -> None:
        self.skills_edit.setPlainText("\n".join(_as_lines(facts.get("skills"))))
        self.projects_edit.setPlainText("\n".join(_as_lines(facts.get("projects"))))
        self.companies_edit.setPlainText("\n".join(_as_lines(facts.get("companies"))))
        try:
            years = float(facts.get("years_experience", 0.0) or 0.0)
        except (TypeError, ValueError):
            years = 0.0
        self.years_spin.setValue(max(0.0, min(60.0, years)))

    def set_llm_ready(self, ready: bool) -> None:
        self._llm_ready = bool(ready)
        self._refresh_actions()

    def set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = bool(busy)
        self.progress.setVisible(self._busy)
        if self._busy and message:
            self._ticker.set_message(message)
        elif not self._busy:
            self._ticker.stop()
        self.profile_combo.setEnabled(not self._busy and bool(self.profile_combo.count()))
        self.new_button.setEnabled(not self._busy)
        has_profile = self._profile_id is not None
        self.rename_button.setEnabled(not self._busy and has_profile)
        self.delete_button.setEnabled(not self._busy and has_profile)
        self._refresh_actions()

    def set_status(self, message: str, *, error: bool = False) -> None:
        self._ticker.stop()
        self._show_status(message, error=error)

    def _show_status(self, message: str, *, error: bool = False) -> None:
        self.status_label.setText(message)
        color = styles.DANGER if error else styles.MUTED
        self.status_label.setStyleSheet(f"color: {color};")

    def _refresh_actions(self) -> None:
        ready = self._profile_id is not None and not self._busy
        self.resume_button.setEnabled(ready)
        self.jd_button.setEnabled(ready)
        self.paste_button.setEnabled(ready)
        self.save_button.setEnabled(ready)
        self.extract_button.setEnabled(
            ready and self._has_resume_text and self._llm_ready
        )

    # --- handlers -------------------------------------------------------
    def _on_combo_changed(self, index: int) -> None:
        if index < 0:
            return
        profile_id = self.profile_combo.itemData(index)
        if profile_id != self._profile_id:
            self.profile_switch_requested.emit(profile_id)

    def _on_new(self) -> None:
        name = self._ask_name("New profile", "Name for the new profile (for example 'Backend role'):")
        if name:
            self.profile_create_requested.emit(name)

    def _on_rename(self) -> None:
        if self._profile_id is None:
            return
        name = self._ask_name("Rename profile", "New profile name:", self._profile_name)
        if name and name != self._profile_name:
            self.profile_rename_requested.emit(self._profile_id, name)

    def _on_delete(self) -> None:
        if self._profile_id is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete profile",
            f"Delete profile '{self._profile_name}'?\n\n"
            "Its resume, job description, chunks and weak-topic statistics will be removed. "
            "Past sessions stay in History without a profile.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.profile_delete_requested.emit(self._profile_id)

    def _on_upload_resume(self) -> None:
        if self._profile_id is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose your resume", "", _DOC_FILTER
        )
        if path:
            self.resume_requested.emit(self._profile_id, path)

    def _on_upload_jd(self) -> None:
        if self._profile_id is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose the job description", "", _DOC_FILTER
        )
        if path:
            self.jd_file_requested.emit(self._profile_id, path)

    def _on_use_pasted(self) -> None:
        if self._profile_id is None:
            return
        text = self.jd_text_edit.toPlainText().strip()
        if not text:
            self.set_status("Paste a job description first.", error=True)
            return
        self.jd_text_requested.emit(self._profile_id, text)

    def _on_extract(self) -> None:
        if self._profile_id is None:
            return
        self.extract_requested.emit(self._profile_id)

    def _on_save_facts(self) -> None:
        if self._profile_id is None:
            return
        facts = {
            "skills": _split_lines(self.skills_edit.toPlainText()),
            "projects": _split_lines(self.projects_edit.toPlainText()),
            "companies": _split_lines(self.companies_edit.toPlainText()),
            "years_experience": round(float(self.years_spin.value()), 1),
        }
        self.save_facts_requested.emit(self._profile_id, facts)

    def _ask_name(self, title: str, prompt: str, default: str = "") -> str:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(self, title, prompt, text=default)
        return " ".join(text.split()).strip() if ok else ""


def _split_lines(text: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        item = raw.strip().lstrip("-•*").strip()
        if not item:
            continue
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    return items


def _as_lines(value) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("FieldLabel")
    return label
