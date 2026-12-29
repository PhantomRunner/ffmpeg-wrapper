"""Settings: a list of sections with their current values, and one open section.

The window owns the services. This page keeps the controls, shows what the services report
and says when another FFmpeg was chosen.
"""
import re
import sys
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.domain.capabilities import EncoderStatus
from media_wrapper.domain.operations import MediaOperation
from media_wrapper.domain.output_naming import draft_output_name
from media_wrapper.domain.workbench_preferences import DEFAULT_PALETTE
from media_wrapper.i18n import language, resolve_language, t
from media_wrapper.infrastructure.ffmpeg.binary_resolver import sidecar_directory
from media_wrapper.ui.home_page import ElidedLabel
from media_wrapper.ui.theme.tokens import SPACING
from media_wrapper.ui.widgets.choice_row import ChoiceRow
from media_wrapper.ui.widgets.motion import set_motion
from media_wrapper.ui.widgets.palette_row import PaletteRow
from media_wrapper.ui.widgets.reveal import Disclosure, Reveal
from media_wrapper.ui.widgets.section_rail import SectionPages, SectionRail
from media_wrapper.ui.widgets.setup_card import large_button
from media_wrapper.ui.widgets.switch_row import SwitchRow

_COLUMN = 640
_CODECS = {'h264': 'H.264', 'hevc': 'HEVC', 'av1': 'AV1'}
_FAMILIES = {'nvenc': 'NVIDIA', 'qsv': 'Intel Quick Sync', 'amf': 'AMD', 'vaapi': 'VAAPI'}


def _label(text='', role='', *, wrap=True):
    label = QLabel(text)
    label.setWordWrap(wrap)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        label.setProperty('role', role)
    return label


def _button(text, mark=''):
    button = large_button(text)
    if mark:
        button.set_icon(mark)
    return button


def _set_property(widget, name, value):
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def _row(*widgets, stretch=None):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(SPACING)
    for widget in widgets:
        row.addWidget(widget, 1 if widget is stretch else 0)
    if stretch is None:
        row.addStretch()
    return row


class Section(QWidget):
    """A title, one sentence and blocks divided by a line. There are no frames inside."""

    def __init__(self, title, description):
        super().__init__()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(2, 0, 12, 24)
        column = QWidget()
        column.setMaximumWidth(_COLUMN)
        outer.addWidget(column, 1000)
        outer.addStretch(1)
        self.column = QVBoxLayout(column)
        self.column.setContentsMargins(0, 6, 0, 0)
        self.column.setSpacing(0)
        self.column.addWidget(_label(title, 'homeTitle'))
        self.column.addSpacing(4)
        self.column.addWidget(_label(description, 'fieldHelp'))
        self.column.addSpacing(2 * SPACING)
        self.column.addStretch()
        self.blocks = 0

    def block(self, *parts):
        """Parts of one block stay together; a ``Reveal`` brings its own distance to the part above."""
        if self.blocks:
            line = QFrame()
            line.setProperty('role', 'hairline')
            self._insert(line)
        self.blocks += 1
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 14, 0, 14)
        layout.setSpacing(0)
        for index, part in enumerate(parts):
            if index and not isinstance(part, Reveal):
                layout.addSpacing(SPACING)
            if isinstance(part, QWidget):
                layout.addWidget(part)
            else:
                layout.addLayout(part)
        self.column.insertLayout(self.column.count() - 1, layout)

    def _insert(self, widget):
        self.column.insertWidget(self.column.count() - 1, widget)


def _dependent(*parts):
    """The content of a ``Reveal``: nothing at all when closed, one step below its control when open."""
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, SPACING + 2, 0, 0)
    layout.setSpacing(6)
    for part in parts:
        if isinstance(part, QWidget):
            layout.addWidget(part)
        else:
            layout.addLayout(part)
    return content


class SettingsView(QWidget):
    binaries_changed = Signal()
    detect_requested = Signal()
    defaults_changed = Signal()

    def __init__(self, preferences, update_settings) -> None:
        super().__init__()
        self.setObjectName('settingsPage')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, SPACING, 0, 0)
        layout.setSpacing(2 * SPACING)
        self.warning = _label()
        self.warning.setProperty('validation', 'error')
        self.warning.hide()
        layout.addWidget(self.warning)
        body = QHBoxLayout()
        body.setSpacing(4 * SPACING)
        self.rail = SectionRail(t('Sections of the settings'))
        self.pages = SectionPages()
        body.addWidget(self.rail)
        body.addWidget(self.pages, 1)
        layout.addLayout(body, 1)
        self.rail.changed.connect(self.pages.show_page)
        self._report = self._shown_binaries = None
        self._gpu_summary, self._detecting = t('Not checked yet'), False
        for key, title, mark, page in (
                ('appearance', t('Appearance'), 'layout', self._appearance(preferences)),
                ('files', t('Output files'), 'folder', self._files(preferences)),
                ('ffmpeg', 'FFmpeg', 'media', self._ffmpeg(preferences)),
                ('gpu', t('Graphics card'), 'chip', self._graphics(preferences)),
                ('updates', t('Updates'), 'download', self._updates(update_settings)),
                ('diagnostics', t('Diagnostics'), 'info', self._diagnostics(preferences))):
            self.rail.add(key, title, mark)
            self.pages.add(key, page)
        self.rail.buttons['updates'].setVisible(update_settings.updates.installation is not None)
        update_settings.updates.changed.connect(self._summarize)
        self.rail.choose('appearance')
        self._summarize()

    def open(self, section):
        self.rail.choose(section)

    # Appearance

    def _appearance(self, preferences):
        page = Section(t('Appearance'), t('How the program looks. Changes apply at once.'))
        system = ('system', t('System'), '')
        self.theme = ChoiceRow(t('Theme'), (system, ('light', t('Light'), ''), ('dark', t('Dark'), ''),
                                            ('black', t('Black'), t('Black surfaces save power on an OLED screen.'))),
                               getattr(preferences, 'theme', 'system'))
        self.palette_row = PaletteRow(getattr(preferences, 'palette', DEFAULT_PALETTE))
        self.language = ChoiceRow(t('Language'), (system, ('en', 'English', ''), ('ru', 'Русский', '')),
                                  getattr(preferences, 'language', 'system'))
        note = _label('Restart MediaWrapper to change the language. / Перезапустите MediaWrapper, чтобы сменить язык.', 'fieldHelp')
        self.language_note = Reveal(_dependent(note), opener=self.language.buttons[self.language.current])
        self.motion = ChoiceRow(t('Animation'), (
            ('system', t('System'), t('Follows the animation setting of the system.')),
            ('full', t('On'), t('Short transitions show what has changed.')),
            ('reduced', t('Off'), t('Every change is shown at once, without movement.'))), getattr(preferences, 'motion', 'system'))
        self.remember_window = SwitchRow(t('Remember window size and position'), getattr(preferences, 'remember_window', True),
                                         t('The window opens where it was closed.'), off=t('The window opens in its standard size.'))
        self.theme.changed.connect(self._summarize)
        self.palette_row.changed.connect(self._summarize)
        self.motion.changed.connect(set_motion)
        self.language.changed.connect(lambda key: self.language_note.set_open(resolve_language(key) != language()))
        page.block(self.theme)
        page.block(self.palette_row)
        page.block(self.language, self.language_note)
        page.block(self.motion)
        page.block(self.remember_window)
        return page

    # Output files

    def _files(self, preferences):
        page = Section(t('Output files'), t('Defaults apply to newly imported files. Existing drafts and queued jobs keep their settings.'))
        self.output_folder = QLineEdit(getattr(preferences, 'output_folder', ''))
        self.output_folder.setPlaceholderText(t('Empty = each source folder'))
        self.output_folder.setAccessibleName(t('Default output folder'))
        self.browse_output = _button(t('Browse…'), 'folder')
        self.browse_output.setAccessibleName(t('Choose default output folder'))
        self.template = QLineEdit(getattr(preferences, 'naming_template', '{name}_{operation}'))
        self.template.setAccessibleName(t('Default naming template'))
        self.example = _label('', 'fieldHelp')
        self.auto_number = SwitchRow(t('Auto-number conflicting output names by default'), getattr(preferences, 'auto_number', False),
                                     t('A number is added when the name is taken.'), off=t('A taken name is reported before the start.'))
        self.output_folder.textChanged.connect(self._summarize)
        self.output_folder.editingFinished.connect(self.defaults_changed)
        self.template.textChanged.connect(self._show_example)
        self.template.editingFinished.connect(self.defaults_changed)
        self.auto_number.toggled.connect(self.defaults_changed)
        page.block(_label(t('Default output folder'), 'fieldLabel'), _row(self.output_folder, self.browse_output, stretch=self.output_folder))
        page.block(_label(t('Default naming template'), 'fieldLabel'), self.template, self.example)
        page.block(self.auto_number)
        self._show_example()
        return page

    def template_problem(self):
        try:
            draft_output_name(self.template.text(), Path('source.mkv'), MediaOperation.CONVERT, 1, '.mkv')
        except ValueError as error:
            return str(error)
        return ''

    def _show_example(self):
        problem = self.template_problem()
        if problem:
            self.example.setText(t(problem))
        else:
            source = Path(t('Recording') + '.mkv')
            self.example.setText(t('For example: {name}', name=draft_output_name(
                self.template.text(), source, MediaOperation.CONVERT, 1, '.mkv')))
        for widget in (self.example, self.template):
            _set_property(widget, 'validation', 'error' if problem else '')

    # FFmpeg

    def _ffmpeg(self, preferences):
        page = Section('FFmpeg', t('The program that does the actual conversion.'))
        mode, folder = preferences.binary_mode, preferences.binary_directory
        self.status = _label(t('FFmpeg not detected'), 'statusTitle')
        self.location = ElidedLabel()
        self.location.setProperty('role', 'fieldHelp')
        self.detect_button = _button(t('Check again'), 'refresh')
        self.detect_button.setAccessibleName(t('Detect FFmpeg'))
        found = QVBoxLayout()
        found.setSpacing(2)
        found.addWidget(self.status)
        found.addWidget(self.location)
        state = QHBoxLayout()
        state.setSpacing(2 * SPACING)
        state.addLayout(found, 1)
        state.addWidget(self.detect_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.source = ChoiceRow(t('Where to look for FFmpeg'), (
            ('system', t('In the system'), t('The version that is installed for every program (PATH).')),
            ('folder', t('In a folder'), t('The folder that holds both ffmpeg and ffprobe.')),
            ('bundled', t('Next to MediaWrapper'), t('Only the folder below is used. Missing files are reported.'))),
            'bundled' if mode == 'bundled' else 'folder' if folder else 'system')
        self.folder = QLineEdit(folder)
        self.folder.setAccessibleName(t('FFmpeg folder'))
        self.folder.setPlaceholderText(t('Folder with FFmpeg and FFprobe'))
        self.browse_button = _button(t('Browse…'), 'folder')
        self.browse_button.setAccessibleName(t('Choose the folder with FFmpeg and FFprobe'))
        self.folder_reveal = Reveal(_dependent(_row(self.folder, self.browse_button, stretch=self.folder)),
                                    opener=self.source.buttons['system'], opened=self.source.current != 'system')
        self._own_folder = '' if mode == 'bundled' else folder
        self._selection, self._undetected = (self.binary_mode, self.binary_directory), False
        self.source.changed.connect(self._source_changed)
        self.folder.textChanged.connect(self._folder_changed)
        self.folder.editingFinished.connect(self._detect_new)
        self.detect_button.clicked.connect(self._detect)
        page.block(state)
        page.block(self.source, self.folder_reveal)
        return page

    @property
    def binary_mode(self):
        return 'bundled' if self.source.current == 'bundled' else 'external'

    @property
    def binary_directory(self):
        return '' if self.source.current == 'system' else self.folder.text().strip()

    def pick_folder(self, folder):
        self.folder.setText(folder)
        self._detect_new()

    def use_folder(self, folder):
        """Another part of the program found FFmpeg; the caller starts the check."""
        self._own_folder = folder
        if self.source.current != 'folder':
            with QSignalBlocker(self):
                self.source.choose('folder')
        else:
            self.folder.setText(folder)
        self._undetected = False
        self.binaries_changed.emit()

    def _source_changed(self, source):
        with QSignalBlocker(self.folder):
            if source != 'system':
                self.folder.setText(str(sidecar_directory()) if source == 'bundled' else self._own_folder)
        self.folder_reveal.set_open(source != 'system')
        self._selection_changed()
        self._detect_new()

    def _folder_changed(self, text):
        if self.source.current == 'folder':
            self._own_folder = text
        self._selection_changed()

    def _selection_changed(self):
        selection = self.binary_mode, self.binary_directory
        if selection != self._selection:
            self._selection, self._undetected = selection, True
            self.binaries_changed.emit()

    def _detect_new(self):
        if self._undetected:
            self._detect()

    def _detect(self):
        self._undetected = False
        self.detect_requested.emit()

    def show_ffmpeg(self, binaries, status, detecting):
        if binaries:
            version = re.search(r'ffmpeg version (\S+)', binaries.version)
            self.status.setText(f'FFmpeg {version[1]}' if version else 'FFmpeg')
            self.location.set_full(str(Path(binaries.ffmpeg).parent))
        else:
            # The first status sends people to the settings, and they are already here.
            waiting = status == 'Detect FFmpeg in Settings to inspect and process files.'
            self.status.setText(t('Detecting FFmpeg and FFprobe…') if detecting else t('FFmpeg not detected') if waiting else t(status))
            self.location.set_full('')
        self.location.setVisible(bool(binaries))
        _set_property(self.status, 'tone', '' if binaries or detecting else 'problem')
        self.detect_button.setEnabled(not detecting)
        self._shown_binaries, self._detecting = binaries, detecting
        self._summarize()

    # Graphics card

    def _graphics(self, preferences):
        page = Section(t('Graphics card'), t('Can encode video several times faster than the processor.'))
        self.gpu_state = _label('', 'statusTitle')
        self.gpu_note = _label('', 'fieldHelp')
        self.scan_button = _button(t('Check again'), 'refresh')
        self.scan_button.setAccessibleName(t('Scan build / refresh capabilities'))
        self.cancel_scan = _button(t('Cancel'), 'close')
        self.cancel_scan.setAccessibleName(t('Cancel capability scan'))
        self.cancel_scan.hide()
        found = QVBoxLayout()
        found.setSpacing(2)
        found.addWidget(self.gpu_state)
        found.addWidget(self.gpu_note)
        state = QHBoxLayout()
        state.setSpacing(2 * SPACING)
        state.addLayout(found, 1)
        for button in (self.scan_button, self.cancel_scan):
            state.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.test_gpu = SwitchRow(t('Test the graphics card'), getattr(preferences, 'gpu_tests', True),
                                  t('A few short trial encodes after FFmpeg is found.'),
                                  off=t('Without a test the graphics card is not offered.'))
        device = getattr(preferences, 'gpu_device', '')
        self.gpu_device = QLineEdit(device)
        self.gpu_device.setPlaceholderText(t('Optional VAAPI render device, e.g. /dev/dri/renderD128'))
        self.gpu_device.setAccessibleName(t('VAAPI device'))
        # Only Linux has such devices. A saved one is still shown, because it is still used.
        self.asks_device = sys.platform.startswith('linux') or bool(device)
        self.device_reveal = Reveal(_dependent(_label(t('VAAPI device'), 'fieldLabel'), self.gpu_device), opener=self.test_gpu,
                                    opened=self.asks_device and self.test_gpu.isChecked())
        self.test_gpu.toggled.connect(lambda checked: self.device_reveal.set_open(checked and self.asks_device))
        self.capabilities = QTextEdit()
        self.capabilities.setProperty('role', 'code')
        self.capabilities.setReadOnly(True)
        self.capabilities.setTabChangesFocus(True)
        self.capabilities.setFixedHeight(260)
        self.capabilities.setAccessibleName(t('Technical report'))
        self.report = Disclosure(t('Technical report'), _dependent(self.capabilities))
        page.block(state)
        page.block(self.test_gpu, self.device_reveal)
        page.block(self.report)
        return page

    def show_capabilities(self, report, scanning, ready):
        focused = self.scan_button.hasFocus() or self.cancel_scan.hasFocus()
        self.scan_button.setVisible(not scanning)
        self.scan_button.setEnabled(ready)
        self.cancel_scan.setVisible(scanning)
        if focused:
            (self.cancel_scan if scanning else self.scan_button).setFocus(Qt.FocusReason.OtherFocusReason)
        families = {}
        for encoder in report.gpu if report else ():
            codec, _, family = encoder.name.partition('_')
            codecs = families.setdefault(_FAMILIES.get(family, family), [])
            if encoder.status is EncoderStatus.WORKING:
                codecs.append(_CODECS.get(codec, codec))
        working = {family: codecs for family, codecs in families.items() if codecs}
        tested = any(encoder.status in (EncoderStatus.WORKING, EncoderStatus.UNAVAILABLE) for encoder in (report.gpu if report else ()))
        note = ''
        if scanning:
            state = t('Checking the graphics card…')
        elif working:
            state = t('Ready to use')
            note = '\n'.join(f'{family}: {", ".join(codecs)}' for family, codecs in working.items())
        elif report is None:
            state = t('Not checked yet')
            note = '' if ready else t('FFmpeg is needed first.')
        elif tested:
            state, note = t('No encoder works here'), t('The processor is used. The report below has the reasons.')
        else:
            state, note = t('Not tested'), t('The processor is used.')
        self.gpu_state.setText(state)
        self.gpu_note.setText(note)
        self.gpu_note.setVisible(bool(note))
        self._gpu_summary = ', '.join(working) or state
        if report is not self._report or not self.capabilities.toPlainText():
            self._report = report
            self.capabilities.setPlainText(self._report_text(report))
        self._summarize()

    @staticmethod
    def _report_text(report):
        if not report:
            return t('Scan the selected build. Listed encoders are not assumed runtime usable.')
        gpu = '\n'.join(f'{c.name}: {t(c.status.value)}' + (f' — {c.detail}' if c.detail else '') for c in report.gpu)
        return (f"{t('GPU encoders')}:\n{gpu}\n\n{t('Build encoders')}: {', '.join(sorted(report.build.encoders))}"
                f'\n\n{report.build.version}\n{report.build.configuration}')

    # Updates

    def _updates(self, update_settings):
        page = Section(t('Program updates'), t('New versions come from the releases page on GitHub.'))
        self.update_settings = update_settings
        page.block(update_settings)
        return page

    # Diagnostics

    def _diagnostics(self, preferences):
        page = Section(t('Diagnostics'), t('Helps to find out why something went wrong.'))
        self.log_level = ChoiceRow(t('Diagnostic log level'), (
            ('DEBUG', t('Everything'), t('For finding a problem: the log grows quickly.')),
            ('INFO', t('Normal'), t('What the program does, step by step.')),
            ('WARNING', t('Warnings'), t('Warnings and errors only.')),
            ('ERROR', t('Errors'), t('Errors only.'))), preferences.log_level)
        self.log_level.changed.connect(self._summarize)
        self.messages = _button(t('Show'))
        self.messages.setAccessibleName(t('View application messages'))
        messages = QVBoxLayout()
        messages.setSpacing(2)
        messages.addWidget(_label(t('Application messages')))
        messages.addWidget(_label(t('Everything the status line has shown since the start.'), 'fieldHelp'))
        row = QHBoxLayout()
        row.addLayout(messages, 1)
        row.addWidget(self.messages, 0, Qt.AlignmentFlag.AlignVCenter)
        self.private_diagnostics = SwitchRow(
            t('Include private paths, executed arguments and raw task logs'), False,
            t('The report will contain private data. Do not publish it.'),
            off=t('The report can be shared: it has no paths, metadata or raw errors.'))
        self.export_diagnostics = _button(t('Export diagnostics…'), 'download')
        page.block(self.log_level)
        page.block(row)
        page.block(self.private_diagnostics, _row(self.export_diagnostics))
        return page

    def show_warning(self, text):
        self.warning.setText(text)
        self.warning.setVisible(bool(text))

    def _summarize(self, *_):
        """The list answers the usual question, "what is it now?", without opening a section."""
        buttons = self.rail.buttons
        if len(buttons) < len(self.pages.pages) or 'diagnostics' not in buttons:
            return  # Still being built.

        def chosen(row):
            return row.buttons[row.current].text()

        folder = self.output_folder.text().strip()
        buttons['appearance'].set_summary(f'{chosen(self.theme)}, {chosen(self.palette_row).lower()}')
        buttons['files'].set_summary(Path(folder).name or folder if folder else t('Next to the originals'))
        binaries, detecting = self._shown_binaries, self._detecting
        # A daily build is named by its date and a long commit; the date is enough here.
        version = re.sub(r'^(\d{4}-\d\d-\d\d)-.*', r'\1', self.status.text().removeprefix('FFmpeg '))
        buttons['ffmpeg'].set_summary(version if binaries else
                                      t('Searching…') if detecting else t('Not found'), problem=not binaries and not detecting)
        buttons['gpu'].set_summary(self._gpu_summary)
        updates = self.update_settings.updates
        if updates.installation:
            offered = updates.state in ('available', 'ready')
            buttons['updates'].set_summary(t('Version {version} is available', version=updates.update.version) if offered else
                                           t('Version {version}', version=updates.installation.version))
        buttons['diagnostics'].set_summary(t('Log: {level}', level=chosen(self.log_level).lower()))
