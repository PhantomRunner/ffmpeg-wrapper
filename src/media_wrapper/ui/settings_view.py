"""Settings page; all actions are wired by the application window."""

from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.ui.widgets.combo_box import ReadableComboBox
from media_wrapper.ui.widgets.controls import (
    ActionButton,
    FieldRow,
    PanelHeader,
)


class SettingsView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)
        layout.addWidget(PanelHeader('Settings', 'Binary installation, runtime capabilities and diagnostics.'))

        def section(title: str) -> QVBoxLayout:
            card = QFrame()
            card.setProperty('role', 'settingsSection')
            content = QVBoxLayout(card)
            content.setContentsMargins(12, 12, 12, 12)
            content.setSpacing(8)
            heading = QLabel(title)
            heading.setProperty('role', 'sectionTitle')
            content.addWidget(heading)
            layout.addWidget(card)
            return content

        installation = section('FFmpeg installation')
        self.mode = ReadableComboBox()
        for mode in ('external', 'bundled'):
            self.mode.addItem(mode, mode)
        self.mode.setToolTip('External uses PATH or your chosen folder. Bundled requires an explicit folder; there is no fallback.')
        self.folder = QLineEdit()
        self.folder.setPlaceholderText('Optional bin directory (external: empty = PATH)')
        self.browse_button = ActionButton('Browse bin folder')
        self.detect_button = ActionButton('Detect FFmpeg')
        installation.addWidget(FieldRow('Binary source', self.mode))
        installation.addWidget(self.folder)
        controls = QHBoxLayout()
        controls.addWidget(self.browse_button)
        controls.addWidget(self.detect_button)
        controls.addStretch()
        installation.addLayout(controls)
        self.sidecar_button = ActionButton('Select bundled sidecar folder')
        self.sidecar_button.setToolTip('Explicitly select ffmpeg/bin beside the packaged executable. Missing files are reported; PATH is not used as a fallback.')
        installation.addWidget(self.sidecar_button)
        self.status = QLabel('FFmpeg not detected')
        self.status.setProperty('role', 'sourceSummary')
        self.status.setWordWrap(True)
        installation.addWidget(self.status)
        hardware = section('Hardware & capabilities')
        self.test_gpu = QCheckBox('Also runtime-test listed GPU encoders (short synthetic encodes)')
        self.gpu_device = QLineEdit()
        self.gpu_device.setPlaceholderText('Optional VAAPI render device, e.g. /dev/dri/renderD128')
        self.scan_button = ActionButton('Scan build / refresh capabilities')
        self.cancel_scan = ActionButton('Cancel capability scan')
        self.capabilities = QTextEdit()
        self.capabilities.setProperty('role', 'code')
        self.capabilities.setReadOnly(True)
        self.capabilities.setMinimumHeight(110)
        self.capabilities.setMaximumHeight(200)
        self.capabilities.setPlaceholderText('Detected encoders, formats and GPU capabilities appear here.')
        hardware.addWidget(self.test_gpu)
        hardware.addWidget(self.gpu_device)
        scan_actions = QHBoxLayout()
        scan_actions.addWidget(self.scan_button)
        scan_actions.addWidget(self.cancel_scan)
        scan_actions.addStretch()
        hardware.addLayout(scan_actions)
        hardware.addWidget(self.capabilities)
        diagnostics = section('Diagnostics')
        self.log_level = ReadableComboBox()
        self.log_level.addItems(['DEBUG', 'INFO', 'WARNING', 'ERROR'])
        self.private_diagnostics = QCheckBox('Include private paths, executed arguments and raw task logs')
        self.private_diagnostics.setToolTip('Leave unchecked for a shareable summary without paths, metadata or raw errors.')
        self.export_diagnostics = ActionButton('Export diagnostics…')
        diagnostics.addWidget(FieldRow('Diagnostic log &level', self.log_level))
        for widget in (self.private_diagnostics, self.export_diagnostics):
            diagnostics.addWidget(widget)
        layout.addStretch()
