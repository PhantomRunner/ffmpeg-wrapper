"""The first screen as a person uses it: touch, keyboard, reduced motion, interruptions and real files."""
import hashlib
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDropEvent, QFont, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from media_wrapper import i18n
from media_wrapper.domain.tasks import TaskStatus
from media_wrapper.ui.flat_main_window import MainWindow
from media_wrapper.ui.widgets.motion import DURATION, set_motion


def wait(app, predicate, timeout=20):
    end = time.monotonic() + timeout
    while not predicate() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()
    assert predicate()


@pytest.fixture(params=[9])
def real_font(request, monkeypatch):
    """The offscreen platform has no fonts on Windows and measures every letter as a wide box."""
    app = QApplication.instance() or QApplication([])
    path = Path('C:/Windows/Fonts/segoeui.ttf')
    if not path.exists():
        if not QFontDatabase.families():
            pytest.skip('No fonts to measure with')
        yield app
        return
    number = QFontDatabase.addApplicationFont(str(path))
    app.processEvents()
    # Named explicitly: Qt remembers the empty default from windows of earlier tests.
    monkeypatch.setattr(QFontDatabase, 'systemFont', staticmethod(lambda _kind: QFont('Segoe UI', request.param)))
    previous = app.font()
    app.setFont(QFont('Segoe UI', request.param))
    yield app
    app.setFont(previous)
    QFontDatabase.removeApplicationFont(number)


@pytest.fixture(params=['en'])
def home(request, tmp_path, monkeypatch, sample):
    app = QApplication.instance() or QApplication([])
    previous = i18n.language()
    i18n.set_language(request.param)
    set_motion('full')
    monkeypatch.setattr(MainWindow, 'detect', lambda self: None)
    settings = QSettings(str(tmp_path / 'layout.ini'), QSettings.Format.IniFormat)
    window = MainWindow(layout_settings=settings, tools_dir=tmp_path / 'tools')
    set_motion('full')
    window.controller.binaries = sample[0]
    window.resize(1100, 740)
    window.show()
    window.activateWindow()
    window.render()
    app.processEvents()
    yield app, window
    window.controller.cancel_import()
    window.controller.queue.cancel_all()
    wait(app, lambda: not window.controller.busy and not window.controller.queue.running)
    window.close()
    app.processEvents()
    i18n.set_language(previous)
    set_motion('system')


@pytest.fixture
def clip(sample, tmp_path):
    """Make an H.264 and AAC recording of any length without encoding all of it."""
    def make(name='clip.mkv', seconds=1, size='320x180'):
        part, path = tmp_path / f'part_{name}', tmp_path / name
        ffmpeg = [str(sample[0].ffmpeg), '-v', 'error', '-n']
        subprocess.run([*ffmpeg, '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=30:d=1', '-f', 'lavfi', '-i', 'sine=d=1',
                        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(part)],
                       check=True, capture_output=True, timeout=30)
        subprocess.run([*ffmpeg, '-stream_loop', str(seconds - 1), '-i', str(part), '-c', 'copy', str(path)],
                       check=True, capture_output=True, timeout=30)
        part.unlink()
        return path
    return make


def add(app, window, *paths):
    window.controller.import_sources(paths)
    wait(app, lambda: not window.controller.busy)
    window.render()


def finish(app, window):
    session = window.home_session
    wait(app, lambda: session.records and not session.starting and not session.running and not window.controller.busy)
    window.render()


def settled(picker):
    return picker.openness.state() != picker.openness.State.Running


def center(widget):
    return widget.rect().center()


def test_touch_opens_the_list_chooses_a_goal_and_starts(home, clip):
    app, window = home
    page, picker = window.home, window.home.picker
    add(app, window, clip())
    device = QTest.createTouchDevice()

    def tap(widget):
        top = widget.window()
        point = widget.mapTo(top, center(widget))
        QTest.touchEvent(top.windowHandle(), device).press(0, point).commit()
        QTest.touchEvent(top.windowHandle(), device).release(0, point).commit()
        app.processEvents()

    picker.set_expanded(False)
    wait(app, lambda: settled(picker))
    tap(picker.selected_card())
    assert picker.expanded
    wait(app, lambda: settled(picker))
    tap(next(card for card in picker.cards if card.goal.key == 'mp4'))
    assert window.home_session.goal == 'mp4' and not picker.expanded
    wait(app, lambda: settled(picker))
    tap(page.action)
    finish(app, window)
    assert [record.status for record in window.home_session.records] == [TaskStatus.COMPLETED]


def test_touch_targets_are_large_enough(home, clip):
    app, window = home
    add(app, window, clip())
    row = next(iter(window.home.rows.values()))
    window.home.picker.set_expanded(True, animate=False)
    # Rows shrink to their contents a few layout passes later, and buttons must not shrink with them.
    for _ in range(10):
        app.processEvents()
    buttons = [*window.home.picker.cards, window.home.action, window.home.add_files, window.home.choose_folder,
               *(button for button in row.findChildren(type(window.home.add_files).__mro__[1]) if button.isVisible())]
    assert len(buttons) >= 8
    assert not [(b.accessibleName() or b.text(), b.size()) for b in buttons if min(b.width(), b.height()) < 40]


def test_keyboard_alone_is_enough(home, clip):
    app, window = home
    page, picker = window.home, window.home.picker
    add(app, window, clip('first.mkv'), clip('second.mkv'))
    picker.set_current('store')
    picker.set_expanded(False, animate=False)
    first = picker.selected_card()
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Down)
    assert picker.expanded and window.focusWidget() is first
    QTest.keyClick(first, Qt.Key.Key_Down)
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Escape)
    assert not picker.expanded and picker.current == 'store' and window.focusWidget() is first
    QTest.keyClick(first, Qt.Key.Key_Return)
    for _ in range(3):
        QTest.keyClick(window.focusWidget(), Qt.Key.Key_Down)
    chosen = window.focusWidget()
    QTest.keyClick(chosen, Qt.Key.Key_Space)
    assert window.home_session.goal == 'mp4' and window.focusWidget() is chosen
    wait(app, lambda: settled(picker))
    # Folded cards are out of reach, and Tab arrives at the main button.
    seen = []
    for _ in range(40):
        QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
        seen.append(window.focusWidget())
        if seen[-1] is page.action:
            break
    assert page.action in seen
    assert not [card for card in picker.cards if card in seen and card is not chosen]
    QTest.keyClick(page.action, Qt.Key.Key_Return)
    finish(app, window)
    assert [record.status for record in window.home_session.records] == [TaskStatus.COMPLETED] * 2


def test_arrow_keys_change_an_option_and_removing_a_row_keeps_the_focus(home, clip):
    app, window = home
    add(app, window, clip('first.mkv'), clip('second.mkv'))
    window.home_session.choose(goal='chat')
    row = window.home.pages['chat'].findChildren(type(window.home.device))[0]
    selected = next(button for button in row.buttons.values() if button.isChecked())
    selected.setFocus()
    QTest.keyClick(selected, Qt.Key.Key_Right)
    assert window.home_session.options['chat_limit'] == '50'
    rows = list(window.home.rows.values())
    rows[0].setFocus()
    QTest.keyClick(rows[0], Qt.Key.Key_Delete)
    assert list(window.home.rows.values()) == [rows[1]] and window.focusWidget() is rows[1]
    QTest.keyClick(rows[1], Qt.Key.Key_Delete)
    assert not window.home.rows and window.home.zone.isVisible() and window.focusWidget() is window.home.zone.files


def test_the_list_settles_without_moving_what_is_pinned(home):
    app, window = home
    page, picker = window.home, window.home.picker
    picker.set_expanded(False, animate=False)
    app.processEvents()
    pinned = page.action.mapTo(window, QPoint()), page.action.size(), picker.mapTo(window, QPoint())
    values, started = [], time.monotonic()
    picker.set_expanded(True)
    while not settled(picker):
        app.processEvents()
        values.append(picker.openness.value)
        assert (page.action.mapTo(window, QPoint()), page.action.size(), picker.mapTo(window, QPoint())) == pinned
        assert picker.cards[0].y() == 0
    elapsed = time.monotonic() - started
    assert values == sorted(values) and values[-1] == 1.0 and max(values) <= 1.0
    assert DURATION / 1000 * 0.8 <= elapsed <= DURATION / 1000 + 0.25
    tops = [card.y() for card in picker.cards]
    assert tops == sorted(set(tops)) and picker.height() == picker.cards[-1].geometry().bottom() + 1


def test_a_new_choice_interrupts_the_animation_from_where_it_is(home):
    app, window = home
    picker = window.home.picker
    picker.set_expanded(False, animate=False)
    picker.set_expanded(True)
    wait(app, lambda: picker.openness.value > 0.3)
    middle = picker.openness.value
    picker.set_expanded(False)
    app.processEvents()
    assert middle < 1 and 0 < picker.openness.value <= middle
    wait(app, lambda: settled(picker))
    assert picker.openness.value == 0
    assert [card for card in picker.cards if card.isVisible()] == [picker.selected_card()]


def test_fast_repeated_presses_end_in_one_clear_state(home, clip):
    app, window = home
    page, picker = window.home, window.home.picker
    add(app, window, clip())
    changes = []
    picker.changed.connect(changes.append)
    picker.set_current('store')
    picker.set_expanded(False, animate=False)
    for _ in range(11):
        QTest.mouseClick(picker.selected_card(), Qt.MouseButton.LeftButton)
        app.processEvents()
    assert picker.expanded and not changes and window.home_session.goal == 'store'
    window.home_session.choose(goal='mp4')
    window.render()
    for _ in range(5):
        QTest.mouseClick(page.action, Qt.MouseButton.LeftButton)
    finish(app, window)
    assert len(window.controller.queue.records) == 1


def test_reduced_motion_jumps_straight_to_the_end(home):
    app, window = home
    picker = window.home.picker
    set_motion('reduced')
    for expanded in (False, True, False):
        picker.set_expanded(expanded)
        assert settled(picker) and picker.openness.value == float(expanded)
    window.home.action.show_progress('Working', 0.4)
    assert window.home.action.fill.value == 0.4


@pytest.mark.parametrize('home', ['en', 'ru'], indirect=True)
@pytest.mark.parametrize(('real_font', 'width'), [(9, 760), (9, 900), (9, 1280), (9, 1920), (14, 900)], indirect=['real_font'])
def test_nothing_is_cut_at_any_width(real_font, home, clip, width):
    app, window = home
    page = window.home
    add(app, window, clip('A recording with a rather long name 2025-12-20 21-14-05.mkv'))
    window.home_session.choose(folder=str(Path.home()))
    window.resize(width, 640)
    app.processEvents()
    assert window.width() == width
    for goal in ('store', 'edit', 'chat', 'mp4'):
        window.home_session.choose(goal=goal)
        page.picker.set_current(goal)
        window.render()
        for expanded in (True, False):
            page.picker.set_expanded(expanded, animate=False)
            app.processEvents()
            assert page.choice_scroll.horizontalScrollBar().maximum() == 0
            assert page.scroll.horizontalScrollBar().maximum() == 0
            assert page.choice_scroll.widget().width() <= page.choice_scroll.viewport().width()
            assert window.rect().contains(page.action.geometry().translated(page.action.parentWidget().mapTo(window, QPoint())))
            cut = [button.text() for row in page.pages[goal].findChildren(type(page.device)) if row.isVisible()
                   for button in row.buttons.values()
                   if button.fontMetrics().horizontalAdvance(button.text()) > button.width() - 8]
            cut += [button.text() for button in (page.choose_folder, page.reset_folder) if button.width() < button.sizeHint().width()]
            assert not cut, (goal, cut)
        labels = [label for label in page.panel.findChildren(QLabel) if label.isVisible() and label.wordWrap()]
        assert not [label.text() for label in labels if label.height() < label.heightForWidth(label.width())]


def test_cancel_leaves_no_partial_file_and_can_be_continued(home, clip, tmp_path):
    app, window = home
    page, session = window.home, window.home_session
    source = clip('long.mkv', 120, '1280x720')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    output = tmp_path / 'out'
    output.mkdir()
    add(app, window, source)
    session.choose(goal='store', option=('store_device', 'cpu'), folder=str(output))
    window.render()
    before = page.action.mapTo(window, QPoint()), page.action.size()
    page.action.click()
    wait(app, lambda: session.running and session.fraction() > 0, 40)
    window.render()
    assert (page.action.mapTo(window, QPoint()), page.action.size()) == before
    assert page.action.state == 'busy' and not page.choices.isEnabled() and not page.clear.isVisible()
    assert page.secondary.isVisible() and page.secondary.text() == 'Cancel' and page.secondary.isEnabled()
    page.secondary.setFocus()
    QTest.keyClick(page.secondary, Qt.Key.Key_Space)
    finish(app, window)
    assert [record.status for record in session.records] == [TaskStatus.CANCELLED]
    assert not list(output.iterdir()) and hashlib.sha256(source.read_bytes()).hexdigest() == digest
    assert page.choices.isEnabled() and page.summary.text() == 'Cancelled. Originals are untouched.'
    assert page.action.state == 'ready' and page.action.isEnabled() and window.focusWidget() is page.action
    session.choose(goal='mp4')
    window.render()
    page.action.click()
    finish(app, window)
    assert [path.suffix for path in output.iterdir()] == ['.mp4']


def test_finished_files_are_not_repeated(home, clip, tmp_path):
    app, window = home
    page, session = window.home, window.home_session
    add(app, window, clip('first.mkv'))
    session.choose(goal='mp4')
    window.render()
    page.action.setFocus()
    page.action.click()
    finish(app, window)
    assert page.action.state == 'done' and not page.action.isEnabled() and not session.todo()
    assert page.secondary.text() == 'Open folder' and window.focusWidget() is page.secondary
    add(app, window, clip('second.mkv'))
    assert page.action.text() == 'Convert 1 file' and page.action.isEnabled()
    page.action.click()
    finish(app, window)
    assert len(window.controller.queue.records) == 2
    assert sorted(path.name for path in tmp_path.glob('*.mp4')) == ['first_mp4.mp4', 'second_mp4.mp4']
    # Another goal is new work for the same files.
    session.choose(goal='chat')
    window.render()
    assert len(session.todo()) == 2 and page.action.text() == 'Prepare 2 files'


def test_a_file_that_is_not_a_video_does_not_stop_the_others(home, clip, tmp_path):
    app, window = home
    broken = tmp_path / 'broken.mkv'
    broken.write_bytes(b'not a video' * 100)
    add(app, window, clip(), broken)
    session = window.home_session
    session.choose(goal='mp4')
    window.render()
    kinds = {item.path.name: session.state(item).kind for item in session.files}
    assert kinds == {'clip.mkv': 'ready', 'broken.mkv': 'unreadable'}
    window.home.action.click()
    finish(app, window)
    assert [record.status for record in session.records] == [TaskStatus.COMPLETED]


def test_dropped_files_and_folders_are_added(home, clip, tmp_path):
    app, window = home
    folder = tmp_path / 'footage'
    folder.mkdir()
    clip().rename(folder / 'clip.mkv')
    (folder / 'notes.txt').write_text('not media', encoding='utf-8')
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(folder))])
    event = QDropEvent(QPointF(50, 50), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    window.home.dropEvent(event)
    wait(app, lambda: not window.controller.busy)
    assert [item.path.name for item in window.home_session.files] == ['clip.mkv']


def test_expert_switch_shows_the_editor_with_the_same_files(home, clip):
    app, window = home
    add(app, window, clip())
    editor = window.shell.buttons['workspace']
    assert not editor.isVisible()
    window.shell.expert.click()
    assert editor.isVisible()
    editor.click()
    assert window.sources.isVisible() and len(window.draft.items) == 1
    window.shell.expert.click()
    assert window.home.isVisible() and not editor.isVisible()


def test_ffmpeg_is_downloaded_with_one_button(home, monkeypatch, tmp_path):
    from media_wrapper.infrastructure.download import Package
    from media_wrapper.ui.widgets.setup_card import SetupCard
    app, window = home
    used, calls = [], []
    monkeypatch.setattr(window, 'use_ffmpeg', lambda folder: used.append(folder))
    window.controller.binaries = None
    package = Package('9.1', 'http://127.0.0.1:9/ffmpeg.zip', 119467219, '')
    window.setup.package = package
    card = SetupCard(package, None)
    assert card.download.text() == 'Download FFmpeg (119 MB)' and not card.check.isVisibleTo(card)
    linux = SetupCard(None, 'sudo pacman -S ffmpeg')
    assert linux.command.text() == 'sudo pacman -S ffmpeg' and linux.check.isVisibleTo(linux) and linux.download is None

    def fake(tools, event, progress, given):
        calls.append(given)
        for step in range(10):
            progress(step / 10)
            if event.wait(0.01):
                from media_wrapper.domain.inspection import OperationCancelled
                raise OperationCancelled
        return tools / 'bin'

    monkeypatch.setattr('media_wrapper.ui.flat_main_window.install_ffmpeg', fake)
    if window.setup.download is None:
        pytest.skip('This system installs FFmpeg with its package manager')
    window._detected_once = True
    window.render()
    assert window.setup.isVisible() and not window.home.action.isEnabled()
    window.setup.download.click()
    window.install_ffmpeg()
    wait(app, lambda: not window.controller.busy)
    assert used == [tmp_path / 'tools' / 'bin'] and calls == [package]
    window.setup.download.click()
    window.setup.cancel.click()
    wait(app, lambda: not window.controller.busy)
    assert len(used) == 1 and window.setup.download.state == 'ready' and not window.setup.problem.isVisible()


def test_icons_follow_a_theme_that_changes_on_the_open_page(home, clip):
    app, window = home
    add(app, window, clip())
    row = next(iter(window.home.rows.values()))

    def ink():
        image = row.remove.icon().pixmap(18, 18).toImage()
        return max((image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())), key=lambda c: c.alpha()).lightness()

    window.settings_view.theme.choose('light')
    assert ink() < 128
    window.settings_view.theme.choose('dark')
    assert ink() > 128
