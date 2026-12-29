"""Settings dialog: model path, context size, temperature and threads."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import config


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("MockMate settings")
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        title = QLabel("Settings")
        title.setObjectName("Title")
        layout.addWidget(title)

        hint = QLabel(
            "Saved to data/settings.json. Model path, context size and threads "
            "take effect when the model reloads."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(10)

        self.model_edit = QLineEdit(str(settings["model_path"]))
        self.model_edit.setToolTip(
            "A single .gguf file. Download one from Hugging Face (see README.md)."
        )
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_edit, 1)
        model_row.addWidget(browse)
        form.addRow("Model file", model_row)

        self.ctx_spin = QSpinBox()
        self.ctx_spin.setRange(1024, 8192)
        self.ctx_spin.setSingleStep(256)
        self.ctx_spin.setSuffix(" tokens")
        self.ctx_spin.setValue(int(settings["n_ctx"]))
        self.ctx_spin.setToolTip(
            "How much conversation the model can see at once. 4096 is a good default."
        )
        form.addRow("Context size", self.ctx_spin)

        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 1.5)
        self.temp_spin.setSingleStep(0.05)
        self.temp_spin.setDecimals(2)
        self.temp_spin.setValue(float(settings["temperature"]))
        self.temp_spin.setToolTip(
            "Higher gives more varied questions, lower gives more predictable ones."
        )
        form.addRow("Temperature", self.temp_spin)

        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 32)
        self.threads_spin.setValue(int(settings["n_threads"]))
        self.threads_spin.setToolTip(
            "CPU threads used for generation. Physical cores often beat hyperthreads."
        )
        form.addRow("CPU threads", self.threads_spin)

        self.debug_check = QCheckBox(
            "Show which resume/JD chunks were retrieved for each question"
        )
        self.debug_check.setChecked(bool(settings.get("debug_retrieval", False)))
        self.debug_check.setToolTip(
            "Debug option: displays the retrieved resume and job-description excerpts "
            "under each interview question."
        )
        form.addRow("Debug", self.debug_check)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setProperty("class", "primary")
        save.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> dict:
        return {
            "model_path": self.model_edit.text().strip() or str(config.MODEL_PATH),
            "n_ctx": self.ctx_spin.value(),
            "temperature": round(self.temp_spin.value(), 2),
            "n_threads": self.threads_spin.value(),
            "debug_retrieval": self.debug_check.isChecked(),
        }

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a GGUF model",
            str(config.MODELS_DIR),
            "GGUF models (*.gguf);;All files (*)",
        )
        if path:
            self.model_edit.setText(path)
