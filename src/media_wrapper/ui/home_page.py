"""The first screen: files on the left, one question and one button on the right."""
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from media_wrapper.domain.failures import failure_reason
from media_wrapper.domain.goals import (
    audio_tracks,
    edit_program,
    is_already_compact,
    main_video,
)
from media_wrapper.i18n import duration, file_size, number, t, tn
from media_wrapper.ui.home_session import TODO
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import PADDING, SPACING
from media_wrapper.ui.widgets.choice_row import ChoiceRow
from media_wrapper.ui.widgets.goal_picker import Goal, GoalPicker
from media_wrapper.ui.widgets.motion import Transition
from media_wrapper.ui.widgets.progress_button import ProgressButton
from media_wrapper.ui.widgets.setup_card import large_button

TOUCH = 44
_DIMMED = 0.45


def goals():
    return (
        Goal('store', t('Compress for storage'), t('Much smaller files that still look good'), 'compress'),
        Goal('edit', t('Prepare for editing'), t('Opens in DaVinci Resolve, Premiere and others'), 'video'),
        Goal('chat', t('Send in a chat'), t('Fits the size limit of Discord or Telegram'), 'upload'),
        Goal('mp4', t('MP4 that opens anywhere'), t('For phones, TVs, browsers and websites'), 'play'),
    )


def failure_text(record):
    reason = failure_reason(record)
    if reason == 'cut_short' and record.partial_path:
        return t('The recording is damaged and breaks off before its end. The readable part was kept as “{name}”.',
                 name=record.partial_path.name)
    return {
        'cut_short': t('The recording is damaged and breaks off before its end.'),
        'disk_full': t('The disk is full. Free some space or choose another folder.'),
        'source_changed': t('The original file changed during processing. Remove it from the list and add it again.'),
        'folder_lost': t('The destination folder is no longer available. Reconnect the drive or choose another folder.'),
        'too_large': t('The result did not fit the size limit. Choose a larger limit.'),
        'no_access': t('No access to the file or folder. Close programs that use it or choose another folder.'),
        'missing': t('The file was not found. It may have been moved or deleted.'),
        'damaged': t('The original file is damaged and cannot be read to the end.'),
        'gpu': t('The graphics card could not process this file. The next try will use the processor.'),
        'verification': t('The result did not pass the check and was not saved. The original is untouched.'),
        'unknown': t('FFmpeg could not process this file. The original is untouched.'),
    }[reason]


def goal_error_text(error):
    if error.code == 'too_long':
        return tn('Too long for this limit: at most about {n} minute fits.', 'Too long for this limit: at most about {n} minutes fit.',
                  error.values['minutes'])
    return {'no_video': t('There is no video in this file. Audio files can be converted in expert mode.'),
            'unknown_duration': t('The length of this recording is unknown. Choose “MP4 that opens anywhere” first, then send the result.'),
            }[error.code]


def refresh_style(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class DropZone(QFrame):
    """The empty list. Large on purpose: a click, a tap or a drop anywhere on it works."""
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('dropZone')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setSpacing(SPACING)
        layout.addStretch()
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel(t('Drop videos or a folder here'))
        title.setProperty('role', 'homeTitle')
        hint = QLabel(t('OBS recordings, phone videos and most other formats. Originals are never changed.'))
        hint.setProperty('role', 'secondary')
        for label in (title, hint):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
        self.files = large_button(t('Choose files…'))
        self.files.setProperty('variant', 'primary')
        self.folder = large_button(t('Choose a folder…'))
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.files)
        row.addWidget(self.folder)
        row.addStretch()
        for widget in (self.picture, title, hint):
            layout.addWidget(widget)
        layout.addSpacing(SPACING)
        layout.addLayout(row)
        layout.addStretch()
        self.recolor()

    def recolor(self):
        colors = theme_colors(self.window().property('themeResolved'))
        self.picture.setPixmap(icon('upload', 40, colors['accent']).pixmap(40, 40))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


class ElidedLabel(QLabel):
    """Keeps the start and the end of a file name, where the date and extension are."""

    def __init__(self, text='', parent=None):
        super().__init__(parent)
        self.full = ''
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full(text)

    def set_full(self, text):
        if text != self.full:
            self.full = text
            self.setToolTip(text)
            self.setAccessibleName(text)
            self._elide()

    def _elide(self):
        self.setText(QFontMetrics(self.font()).elidedText(self.full, Qt.TextElideMode.ElideMiddle, max(0, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._elide()


class FileRow(QFrame):
    removed = Signal(str)
    details = Signal(object)

    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.item_id, self.path, self.record = item.id, item.path, None
        self.setProperty('role', 'fileRow')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(PADDING, SPACING, SPACING // 2, SPACING)
        layout.setSpacing(SPACING // 2)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.name = ElidedLabel(item.path.name)
        self.name.setProperty('role', 'fileName')
        self.info = ElidedLabel()
        self.info.setProperty('role', 'secondary')
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        for label in (self.name, self.info, self.status):
            text.addWidget(label)
        layout.addLayout(text, 1)
        self.play = self._button('play', t('Open the result'))
        self.folder = self._button('folder', t('Show in folder'))
        self.log = self._button('info', t('Technical details'))
        self.remove = self._button('close', t('Remove from the list'))
        self.play.clicked.connect(lambda: self._open(self.record.result.path))
        self.folder.clicked.connect(lambda: self._open(self.record.result.path.parent))
        self.log.clicked.connect(lambda: self.details.emit(self.record))
        self.remove.clicked.connect(lambda: self.removed.emit(self.item_id))
        for button in (self.play, self.folder, self.log, self.remove):
            layout.addWidget(button)
        self.setAccessibleName(item.path.name)

    def _button(self, name, text):
        button = QPushButton()
        button.icon_name = name
        button.setProperty('variant', 'rowAction')
        button.setFixedSize(TOUCH, TOUCH)
        button.setIconSize(QSize(18, 18))
        button.setToolTip(text)
        button.setAccessibleName(f'{text}: {self.path.name}')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def recolor(self):
        colors = theme_colors(self.window().property('themeResolved'))
        for button in (self.play, self.folder, self.log, self.remove):
            button.setIcon(icon(button.icon_name, 18, colors['secondary']))

    @staticmethod
    def _open(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not self.remove.isHidden():
            self.removed.emit(self.item_id)
            return
        super().keyPressEvent(event)

    def show_state(self, item, state, goal, locked):
        self.record = state.record
        self.info.set_full(self._info(item))
        text, tone = self._status(item, state, goal)
        if self.status.text() != text:
            self.status.setText(text)
        self.status.setVisible(bool(text))
        if self.status.property('tone') != tone:
            self.status.setProperty('tone', tone)
            refresh_style(self.status)
        done = state.kind == 'done'
        self.play.setVisible(done)
        self.folder.setVisible(done)
        self.log.setVisible(state.kind == 'failed')
        self.remove.setVisible(not locked)
        self.setAccessibleDescription('. '.join(part for part in (self.info.full, text) if part))

    @staticmethod
    def _info(item):
        media = item.media if item.inspected else None
        if media is None:
            return ''
        parts, video, sounds = [], main_video(media), len(audio_tracks(media))
        if video is not None and all(video.display_size):
            parts.append('{}×{}'.format(*video.display_size))
            if video.frame_rate:
                rate = float(video.frame_rate)
                parts.append(t('{rate} fps', rate=number(rate, 0 if abs(rate - round(rate)) < 0.05 else 2)))
        if media.duration:
            parts.append(duration(media.duration))
        if media.size_bytes:
            parts.append(file_size(media.size_bytes))
        if sounds != 1:
            parts.append(tn('{n} audio track', '{n} audio tracks', sounds) if sounds else t('no sound'))
        return ' · '.join(parts)

    @staticmethod
    def _status(item, state, goal):
        kind, plan = state.kind, state.plan
        if kind == 'reading':
            return t('Reading the file…'), 'plain'
        if kind == 'unreadable':
            return t('This file cannot be read. It is damaged or is not a video.'), 'problem'
        if kind == 'blocked':
            return goal_error_text(state.error), 'problem'
        if kind == 'problem':
            return t(state.error), 'problem'
        if kind == 'waiting':
            return t('Waiting for its turn'), 'plain'
        if kind == 'running':
            if state.record.stage.startswith('Verifying'):
                return t('Checking the result…'), 'active'
            speed = state.record.progress.speed
            text = t('Processing: {percent}%', percent=number(int(state.fraction * 100)))
            return text + (f' · {number(speed, 1)}×' if speed else ''), 'active'
        if kind == 'cancelled':
            return t('Cancelled'), 'plain'
        if kind == 'failed':
            return failure_text(state.record), 'problem'
        if kind == 'done':
            size, before = state.record.result.size_bytes or 0, item.media.size_bytes or 0
            text = t('Done: {size}', size=file_size(size))
            if goal in ('store', 'chat') and before:
                change = round((size / before - 1) * 100)
                if size > before:
                    return t('The result is larger than the original ({size}). Keep the original: it was already well compressed.',
                             size=file_size(size)), 'problem'
                if change:
                    text += f' (−{number(-change)}%)'
            return text, 'success'
        if goal == 'store' and is_already_compact(item.media):
            return t('Already well compressed, so little can be gained'), 'problem'
        if plan.copies_video:
            return t('The picture is copied without quality loss, this is quick'), 'plain'
        parts = [t('about {size}', size=file_size(plan.estimated_bytes))] if plan.estimated_bytes else []
        if plan.height:
            parts.append(t('{height}p, {rate} fps', height=plan.height, rate=plan.fps))
        return ' · '.join(parts), 'plain'


class HomePage(QWidget):
    files_requested = Signal()
    folder_requested = Signal()
    dropped = Signal(object)
    destination_requested = Signal()
    details_requested = Signal(object)
    queue_dismissed = Signal(object)
    queue_started = Signal()

    def __init__(self, session, setup, *, first_run=True, parent=None):
        super().__init__(parent)
        self.setObjectName('homePage')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.session, self.setup = session, setup
        self.setAcceptDrops(True)
        self.rows = {}
        self._theme = None
        columns = QHBoxLayout(self)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(PADDING + 4)
        columns.addLayout(self._files_column(), 1)
        self.panel = self._goal_column(first_run)
        columns.addWidget(self.panel)
        session.changed.connect(self.refresh)

    # Building

    def _files_column(self):
        column = QVBoxLayout()
        column.setSpacing(SPACING)
        column.addWidget(self.setup)
        self.leftover = QFrame()
        self.leftover.setProperty('role', 'notice')
        row = QHBoxLayout(self.leftover)
        row.setContentsMargins(PADDING, SPACING // 2, SPACING // 2, SPACING // 2)
        self.leftover_text = QLabel()
        self.leftover_text.setWordWrap(True)
        resume, dismiss = large_button(t('Continue')), large_button(t('Remove from the queue'), quiet=True)
        resume.clicked.connect(self.queue_started)
        dismiss.clicked.connect(lambda: self.queue_dismissed.emit(self.session.leftover()))
        row.addWidget(self.leftover_text, 1)
        row.addWidget(resume)
        row.addWidget(dismiss)
        column.addWidget(self.leftover)
        self.zone = DropZone()
        self.zone.clicked.connect(self.files_requested)
        self.zone.files.clicked.connect(self.files_requested)
        self.zone.folder.clicked.connect(self.folder_requested)
        column.addWidget(self.zone, 1)
        self.listing = QWidget()
        listing = QVBoxLayout(self.listing)
        listing.setContentsMargins(0, 0, 0, 0)
        listing.setSpacing(SPACING)
        header = QHBoxLayout()
        header.setSpacing(SPACING // 2)
        self.count = QLabel()
        self.count.setProperty('role', 'homeTitle')
        self.add_files = large_button(t('Add files…'))
        self.add_files.set_icon('plus')
        self.add_files.clicked.connect(self.files_requested)
        self.add_folder = large_button(t('Folder…'))
        self.add_folder.clicked.connect(self.folder_requested)
        self.add_folder.set_icon('folder')
        self.add_folder.setAccessibleName(t('Add a folder'))
        self.add_folder.setToolTip(t('Add a folder'))
        self.clear = large_button(t('Clear'), quiet=True)
        self.clear.set_icon('trash')
        self.clear.setToolTip(t('Clear the list'))
        self.clear.setAccessibleName(t('Clear the list'))
        self.clear.clicked.connect(self.session.clear)
        header.addWidget(self.count, 1)
        for button in (self.add_files, self.add_folder, self.clear):
            header.addWidget(button)
        listing.addLayout(header)
        body = QWidget()
        self.row_layout = QVBoxLayout(body)
        self.row_layout.setContentsMargins(0, 0, 0, 0)
        self.row_layout.setSpacing(SPACING // 2 + 2)
        self.row_layout.addStretch()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setWidget(body)
        listing.addWidget(self.scroll, 1)
        column.addWidget(self.listing, 1)
        return column

    def _goal_column(self, first_run):
        panel = QFrame()
        panel.setObjectName('goalPanel')
        layout = QVBoxLayout(panel)
        # The scroll bar takes the space of the right padding, so cards keep their width when it appears.
        edge = PADDING + 4
        layout.setContentsMargins(edge, PADDING, 0, edge)
        layout.setSpacing(SPACING)
        self.choices = QWidget()
        choices = QVBoxLayout(self.choices)
        choices.setContentsMargins(0, 0, edge, 0)
        choices.setSpacing(PADDING + 2)
        title = QLabel(t('What should be done?'))
        title.setProperty('role', 'homeTitle')
        choices.addWidget(title)
        session = self.session
        self.picker = GoalPicker(goals(), session.goal, expanded=first_run)
        self.picker.changed.connect(lambda goal: session.choose(goal=goal))
        choices.addWidget(self.picker)
        self.pages = {}
        for goal, build in (('store', self._store_options), ('edit', self._edit_options), ('chat', self._chat_options),
                            ('mp4', self._mp4_options)):
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(PADDING + 2)
            build(page_layout)
            choices.addWidget(page)
            self.pages[goal] = page
        choices.addLayout(self._destination())
        choices.addStretch()
        self.dimming = QGraphicsOpacityEffect(self.choices)
        self.dimming.setEnabled(False)
        self.choices.setGraphicsEffect(self.dimming)
        self.dim = Transition(self, self._apply_dim, 1.0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(self.choices)
        self.choice_scroll = scroll
        bar = scroll.verticalScrollBar()
        bar.rangeChanged.connect(lambda _low, high: choices.setContentsMargins(
            0, 0, edge - bar.sizeHint().width() if high else edge, 0))
        layout.addWidget(scroll, 1)
        self.footer = QWidget()
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, edge, 0)
        footer.setSpacing(SPACING)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setMinimumHeight(TOUCH)
        self.secondary = large_button('')
        self.secondary.clicked.connect(self._secondary_pressed)
        footer.addWidget(self.summary, 1)
        footer.addWidget(self.secondary)
        layout.addWidget(self.footer)
        self.action = ProgressButton()
        self.action.clicked.connect(session.start)
        action = QHBoxLayout()
        action.setContentsMargins(0, 0, edge, 0)
        action.addWidget(self.action)
        layout.addLayout(action)
        return panel

    def _choice(self, layout, name, title, choices, *, columns=0, current=None):
        row = ChoiceRow(title, choices, current or self.session.options[name], columns=columns)
        row.changed.connect(lambda value: self.session.choose(option=(name, value)))
        layout.addWidget(row)
        return row

    def _store_options(self, layout):
        self._choice(layout, 'store_quality', t('Quality'), (
            ('high', t('High'), t('Almost no visible difference. The file is larger.')),
            ('balanced', t('Balanced'), t('A good choice for recordings you want to keep.')),
            ('small', t('Small file'), t('Fine details may become softer in fast scenes.')),
        ))
        self.device = self._choice(layout, 'store_device', t('Processing'), (
            ('gpu', t('Faster'), t('The graphics card does the work.')),
            ('cpu', t('Smaller file'), t('The processor works several times longer, but saves more space at the same quality.')),
        ))
        self.no_gpu = QLabel(t('No suitable graphics card was found, so the processor does the work. This takes longer.'))
        self.no_gpu.setProperty('role', 'fieldHelp')
        self.no_gpu.setWordWrap(True)
        layout.addWidget(self.no_gpu)

    def _edit_options(self, layout):
        program = edit_program(self.session.options, self.session.platform)
        self.program = self._choice(layout, 'edit_program', t('Editing program'), (
            ('resolve-linux', t('DaVinci on Linux'), t('DNxHR with uncompressed sound: the free version on Linux opens it. Files are very large.')),
            ('resolve', t('DaVinci'), t('For Windows and macOS. Only the sound is converted, the picture stays as it is.')),
            ('other', t('Another'), t('MP4 for Premiere Pro, CapCut, Kdenlive and most other programs.')),
        ), current=program)
        self.edit_size = self._choice(layout, 'edit_size', t('File size'), (
            ('full', t('Full quality'), t('For the final video.')),
            ('light', t('Lighter'), t('About three times smaller. Good for a draft or a slow disk.')),
        ))

    def _chat_options(self, layout):
        self._choice(layout, 'chat_limit', t('Size limit'), (
            ('10', t('{size} MB', size=10), t('Discord without a subscription.')),
            ('50', t('{size} MB', size=50), t('Discord Nitro Basic.')),
            ('500', t('{size} MB', size=500), t('Discord Nitro.')),
            ('2000', t('{size} GB', size=2), t('Telegram.')),
        ), columns=4)
        self.sound_slot = QVBoxLayout()
        layout.addLayout(self.sound_slot)
        self.sound, self._sound_key = None, None

    def _mp4_options(self, layout):
        note = QLabel(t('H.264 video with AAC sound. If the recording already uses them, it is repackaged in seconds without quality loss.'))
        note.setProperty('role', 'fieldHelp')
        note.setWordWrap(True)
        layout.addWidget(note)

    def _destination(self):
        box = QVBoxLayout()
        box.setSpacing(SPACING // 2 + 2)
        heading = QLabel(t('Save to'))
        heading.setProperty('role', 'fieldLabel')
        self.destination = ElidedLabel()
        self.folder_buttons = row = QHBoxLayout()
        row.setSpacing(SPACING // 2)
        self.choose_folder = large_button(t('Choose a folder…'))
        self.choose_folder.clicked.connect(self.destination_requested)
        self.reset_folder = large_button(t('Next to the original'), quiet=True)
        self.reset_folder.clicked.connect(lambda: self.session.choose(folder=''))
        row.addWidget(self.choose_folder)
        row.addWidget(self.reset_folder)
        row.addStretch()
        box.addWidget(heading)
        box.addWidget(self.destination)
        box.addLayout(row)
        return box

    # State

    def _apply_dim(self):
        self.dimming.setOpacity(self.dim.value)
        # An opacity effect renders through a buffer; do not pay for it at full opacity.
        self.dimming.setEnabled(self.dim.value < 1)

    def refresh(self):
        session = self.session
        self.recolor()
        busy = session.starting or session.running
        states = {item.id: session.state(item) for item in session.files}
        self._refresh_files(busy, states)
        self._refresh_choices(busy)
        self._refresh_action(busy, states)

    def recolor(self):
        """Icons are pictures. They follow the theme of the system even while this page is open."""
        theme = self.window().property('themeResolved')
        if theme != self._theme:
            self._theme = theme
            self.zone.recolor()
            for row in self.rows.values():
                row.recolor()

    def _refresh_files(self, busy, states):
        files = self.session.files
        known = {item.id for item in files}
        for item_id in tuple(self.rows.keys() - known):
            row = self.rows.pop(item_id)
            self.row_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        for item in files:
            row = self.rows.get(item.id)
            if row is None:
                row = self.rows[item.id] = FileRow(item)
                row.removed.connect(self._remove)
                row.details.connect(self.details_requested)
                self.row_layout.insertWidget(self.row_layout.count() - 1, row)
                row.recolor()
            row.show_state(item, states[item.id], self.session.goal, busy)
        self.zone.setVisible(not files)
        self.listing.setVisible(bool(files))
        self.clear.setVisible(not busy)
        size = sum(item.media.size_bytes or 0 for item in files if item.inspected)
        self.count.setText(tn('{n} file', '{n} files', len(files)) + (f' · {file_size(size)}' if size else ''))
        leftover = len(self.session.leftover())
        self.leftover.setVisible(bool(leftover))
        self.leftover_text.setText(tn('{n} file is waiting in the queue', '{n} files are waiting in the queue', leftover))

    def _remove(self, item_id):
        ids = list(self.rows)
        index = ids.index(item_id)
        focus = self.rows[item_id].isAncestorOf(self.focusWidget()) if self.focusWidget() else False
        self.session.remove(item_id)
        self.refresh()
        if focus:
            # Keep the keyboard position when a row disappears.
            following = list(self.rows.values())[min(index, len(self.rows) - 1):]
            (following[0] if following else self.zone.files).setFocus(Qt.FocusReason.OtherFocusReason)

    def _refresh_choices(self, busy):
        session = self.session
        for goal, page in self.pages.items():
            page.setVisible(goal == session.goal)
        self.device.setVisible(session.gpu_available)
        self.no_gpu.setVisible(session.controller.capabilities is not None and not session.gpu_available)
        self.edit_size.setVisible(edit_program(session.options, session.platform) == 'resolve-linux')
        self._refresh_sound()
        self.destination.set_full(session.folder or t('Next to the original file'))
        self.reset_folder.setVisible(bool(session.folder))
        if self.choices.isEnabled() == busy:
            focus = self.focusWidget()
            if busy and focus is not None and self.choices.isAncestorOf(focus):
                self.secondary.setFocus(Qt.FocusReason.OtherFocusReason)
            self.choices.setEnabled(not busy)
            self.dim.go(_DIMMED if busy else 1.0)

    def _refresh_sound(self):
        """OBS writes several tracks; a chat plays only one, so ask which."""
        count = self.session.audio_choices
        titles = next((tuple(s.title or '' for s in audio_tracks(item.media)) for item in self.session.files
                       if item.inspected and len(audio_tracks(item.media)) == count), ())
        key = titles if count > 1 else ()
        if key == self._sound_key:
            return
        self._sound_key = key
        if self.sound is not None:
            self.sound_slot.removeWidget(self.sound)
            self.sound.hide()
            self.sound.deleteLater()
            self.sound = None
        if key:
            choices = tuple((str(index), str(index + 1), t('Track “{name}”.', name=title) if title else
                             t('Usually the first track holds all sounds together.') if index == 0 else '')
                            for index, title in enumerate(key[:8]))
            current = min(self.session.audio_ordinal, len(choices) - 1)
            self.sound = ChoiceRow(t('Audio track'), choices, str(current), columns=min(len(choices), 6))
            self.sound.changed.connect(lambda value: self.session.choose(audio_ordinal=int(value)))
            self.sound_slot.addWidget(self.sound)

    def _refresh_action(self, busy, states):
        session = self.session
        files = session.files
        todo = tuple(item for item in files if states[item.id].kind in TODO)
        records = session.records
        ended = bool(records) and not busy
        focused = self.window().focusWidget() is self.action  # also while another program is in front
        summary, tone, secondary = '', 'plain', ''
        if session.starting:
            self.action.show_progress(t('Preparing…'), 0)
            secondary = t('Cancel')
        elif session.running:
            run = {record.id for record in records}
            finished = sum(state.kind in ('done', 'failed', 'cancelled') and state.record.id in run for state in states.values())
            percent = number(int(session.fraction() * 100))
            text = t('Processing… {percent}%', percent=percent)
            if len(records) > 1:
                text = t('File {index} of {count} · {percent}%', index=min(finished + 1, len(records)), count=len(records), percent=percent)
            self.action.show_progress(text, session.fraction())
            left = session.remaining_seconds()
            summary = t('About {time} left', time=duration(left)) if left else t('Estimating the time…')
            secondary = t('Cancel')
        else:
            summary, tone = self._result_summary() if ended else ('', 'plain')
            if ended and session.output_folder():
                secondary = t('Open folder')
            if not session.controller.binaries:
                self.action.show_ready(t('Looking for FFmpeg…') if session.reading else t('FFmpeg is needed first'), False)
            elif not files:
                self.action.show_ready(t('Add files to begin'), False)
            elif session.reading:
                self.action.show_ready(t('Reading files…'), False)
            elif not todo:
                if ended and not any(state.kind in ('failed', 'blocked') for state in states.values()):
                    self.action.show_result(t('Done'))
                else:
                    self.action.show_ready(self._verb(0), False)
            else:
                space = session.missing_space(todo)
                if space:
                    summary, tone = t('Not enough disk space: {needed} needed, {free} free.',
                                      needed=file_size(space[0]), free=file_size(space[1])), 'problem'
                again = all(states[item.id].kind in ('failed', 'cancelled') for item in todo)
                self.action.show_ready(tn('Try {n} file again', 'Try {n} files again', len(todo)) if again else self._verb(len(todo)),
                                       space is None)
            if session.message:
                summary, tone = t(session.message), 'problem'
        self.summary.setText(summary)
        self.summary.setAccessibleName(summary)
        if self.summary.property('tone') != tone:
            self.summary.setProperty('tone', tone)
            refresh_style(self.summary)
        if secondary:
            self.secondary.setText(secondary)
            self.secondary.setAccessibleName(secondary)
        self.secondary.setVisible(bool(secondary))
        # The main button is pinned to the bottom edge, so this row never moves it.
        self.footer.setVisible(bool(summary or secondary))
        if focused and not self.action.isEnabled() and secondary:
            self.secondary.setFocus(Qt.FocusReason.OtherFocusReason)

    def _verb(self, count):
        if not count:
            return {'store': t('Compress'), 'edit': t('Prepare'), 'chat': t('Prepare'), 'mp4': t('Convert')}[self.session.goal]
        if self.session.goal == 'store':
            return tn('Compress {n} file', 'Compress {n} files', count)
        if self.session.goal == 'mp4':
            return tn('Convert {n} file', 'Convert {n} files', count)
        return tn('Prepare {n} file', 'Prepare {n} files', count)

    def _result_summary(self):
        from media_wrapper.domain.tasks import TaskStatus
        records = self.session.records
        done = sum(record.status == TaskStatus.COMPLETED for record in records)
        failed = sum(record.status == TaskStatus.FAILED for record in records)
        if not done:
            return (t('Failed: {count}.', count=failed), 'problem') if failed else (t('Cancelled. Originals are untouched.'), 'plain')
        text = tn('{n} file is ready.', '{n} files are ready.', done)
        saved = self.session.saved_bytes()
        if self.session.goal in ('store', 'chat') and saved > 0:
            text += ' ' + t('{size} saved.', size=file_size(saved))
        if failed:
            text += ' ' + t('Failed: {count}.', count=failed)
        return text, 'problem' if failed else 'success'

    def _secondary_pressed(self):
        if self.session.starting or self.session.running:
            self.session.cancel()
            self.action.setFocus(Qt.FocusReason.OtherFocusReason)
        elif folder := self.session.output_folder():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # Window size and drops

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.panel.setFixedWidth(max(348, min(430, round(self.width() * 0.4))))
        compact = self.width() - self.panel.width() < 520
        self.add_folder.setText('' if compact else t('Folder…'))
        self.clear.setText('' if compact else t('Clear'))
        # One under the other when a large system font needs more than the panel offers.
        needed = self.choose_folder.sizeHint().width() + self.reset_folder.sizeHint().width() + SPACING
        self.folder_buttons.setDirection(QBoxLayout.Direction.TopToBottom if needed > self.panel.width() - 2 * PADDING - 24 else
                                         QBoxLayout.Direction.LeftToRight)

    def _highlight(self, active):
        if self.zone.property('active') != active:
            self.zone.setProperty('active', active)
            refresh_style(self.zone)

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() for url in event.mimeData().urls()):
            self._highlight(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self._highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._highlight(False)
        paths = tuple(Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile())
        if paths:
            event.acceptProposedAction()
            self.dropped.emit(paths)
