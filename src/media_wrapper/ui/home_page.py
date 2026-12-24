"""The first screen: files on the left, one question and one button on the right."""

from PySide6.QtCore import QEvent, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from media_wrapper.domain.failures import failure_reason
from media_wrapper.domain.goals import (
    audio_tracks,
    is_already_compact,
    main_video,
)
from media_wrapper.i18n import duration, file_size, number, t, tn
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.theme.icons import icon
from media_wrapper.ui.theme.tokens import PADDING, SPACING
from media_wrapper.ui.widgets.goal_picker import Goal
from media_wrapper.ui.widgets.setup_card import large_button

TOUCH = 44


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
