"""The settings as a person uses them: touch, keyboard, reduced motion, interruptions and saved choices."""
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QScroller
from test_home import real_font, wait  # noqa: F401 - shared pytest fixture

from media_wrapper import i18n
from media_wrapper.domain.capabilities import (
    BuildCapabilities,
    CapabilityReport,
    EncoderCapability,
    EncoderStatus,
)
from media_wrapper.domain.workbench_preferences import WorkbenchPreferences
from media_wrapper.infrastructure.ffmpeg.binary_resolver import (
    Binaries,
    sidecar_directory,
)
from media_wrapper.ui.flat_main_window import MainWindow
from media_wrapper.ui.theme import theme_colors
from media_wrapper.ui.widgets.motion import DURATION, set_motion
from media_wrapper.ui.widgets.switch_row import SwitchRow
from media_wrapper.ui.widgets.theme_wash import DURATION as WASH

SECTIONS = ['appearance', 'files', 'ffmpeg', 'gpu', 'updates', 'diagnostics']


def report(**states):
    build = BuildCapabilities('ffmpeg version 8.0', 'configuration: --enable-gpl', frozenset({'libx264'}))
    return CapabilityReport(build, tuple(EncoderCapability(name, True, state) for name, state in states.items()))


@pytest.fixture(params=['en'])
def settings(request, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    previous = i18n.language()
    i18n.set_language(request.param)
    detected = []
    monkeypatch.setattr(MainWindow, 'detect', lambda self: detected.append(
        (self.settings_view.binary_mode, self.settings_view.binary_directory)))
    window = MainWindow(layout_settings=QSettings(str(tmp_path / 'layout.ini'), QSettings.Format.IniFormat),
                        installation=SimpleNamespace(version='3.1.1'))
    window.updates.timer.stop()
    set_motion('full')
    window.resize(1100, 740)
    window.show()
    window.activateWindow()
    window.shell.set_page('settings')
    wait(app, lambda: settled(window.shell.stack.arrival))
    detected.clear()
    yield app, window, detected
    window.close()
    app.processEvents()
    i18n.set_language(previous)
    set_motion('system')


def settled(*transitions):
    return all(transition.state() != transition.State.Running for transition in transitions)


def touch(window, device, start, end=None, steps=8):
    QTest.touchEvent(window, device).press(0, start).commit()
    if end is not None:
        for step in range(1, steps + 1):
            QTest.qWait(12)
            QTest.touchEvent(window, device).move(0, start + (end - start) * step / steps).commit()
    QTest.touchEvent(window, device).release(0, end or start).commit()
    QApplication.processEvents()


def test_touch_opens_a_section_and_changes_what_is_in_it(settings):
    app, window, _ = settings
    view, device = window.settings_view, QTest.createTouchDevice()

    def tap(widget, point=None):
        touch(window, device, widget.mapTo(window, point or widget.rect().center()))

    tap(view.rail.buttons['files'])
    assert view.rail.current == view.pages.current == 'files'
    # The new page takes a press at once, before the movement ends; the text is part of the target.
    assert not settled(view.pages.arrival)
    tap(view.auto_number, QPoint(20, view.auto_number.height() // 2))
    wait(app, lambda: view.auto_number.isChecked(), 2)
    assert window.controller.defaults['auto_number'] is True
    tap(view.rail.buttons['ffmpeg'])
    tap(view.source.buttons['folder'])
    wait(app, lambda: view.folder.isVisible() and settled(view.folder_reveal.openness), 2)
    assert view.folder.visibleRegion().boundingRect().height() == view.folder.height()


@pytest.mark.parametrize('height', [600, 900])  # The section scrolls in the first and fits in the second.
def test_every_quick_tap_counts(settings, height):
    app, window, _ = settings
    view, device = window.settings_view, QTest.createTouchDevice()
    window.resize(1100, height)
    app.processEvents()
    page, target = view.pages.pages['appearance'], view.remember_window
    page.ensureWidgetVisible(target)
    app.processEvents()
    assert (page.verticalScrollBar().maximum() > 0) is (height == 600)
    changes, before, interval = [], target.isChecked(), QApplication.doubleClickInterval()
    target.toggled.connect(changes.append)
    for _ in range(4):
        touch(window, device, target.mapTo(window, target.rect().center()))
        assert not target.isDown()
    assert changes == [not before, before, not before, before]
    assert QApplication.doubleClickInterval() == interval > 0


def test_a_quick_second_touch_still_scrolls(settings):
    app, window, _ = settings
    view, device = window.settings_view, QTest.createTouchDevice()
    window.resize(1100, 600)
    app.processEvents()
    page, target = view.pages.pages['appearance'], view.remember_window
    page.ensureWidgetVisible(target)
    app.processEvents()
    bar, before = page.verticalScrollBar(), target.isChecked()
    start, place = target.mapTo(window, target.rect().center()), bar.value()
    touch(window, device, start)
    touch(window, device, start, start + QPoint(0, 60))
    wait(app, lambda: bar.value() < place, 2)
    QScroller.scroller(page.viewport()).stop()
    assert target.isChecked() is not before and not target.isDown()
    assert QApplication.doubleClickInterval() > 0


def test_a_mouse_double_click_reaches_the_section_as_one(settings):
    app, window, _ = settings
    view = window.settings_view
    window.resize(1100, 600)
    app.processEvents()
    page, target = view.pages.pages['appearance'], view.remember_window
    page.ensureWidgetVisible(target)
    app.processEvents()
    seen = []

    class Seen(QObject):
        def eventFilter(self, _watched, event):
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                seen.append(event.type())
            return False

    seer = Seen()
    target.installEventFilter(seer)
    QTest.mouseDClick(target, Qt.MouseButton.LeftButton)
    assert seen[-1] == QEvent.Type.MouseButtonDblClick


def test_touch_scrolls_a_long_section_without_pressing_anything(settings):
    app, window, _ = settings
    view, device = window.settings_view, QTest.createTouchDevice()
    window.resize(800, 600)
    view.open('gpu')
    view.report.set_open(True, animate=False)
    wait(app, lambda: settled(view.pages.arrival))
    app.processEvents()
    page, checked = view.pages.pages['gpu'], view.test_gpu.isChecked()
    bar, scroller = page.verticalScrollBar(), QScroller.scroller(page.viewport())
    assert bar.maximum() > 0
    # After a short way the page has kept up with the finger, which is lifted over the same switch.
    for way in (40, 120):
        start = view.test_gpu.mapTo(window, view.test_gpu.rect().center())
        touch(window, device, start, start - QPoint(0, way))
        wait(app, lambda: bar.value() > 0, 2)
        assert view.test_gpu.isChecked() is checked and not view.test_gpu.isDown(), way
        scroller.stop()
        bar.setValue(0)
        app.processEvents()


@pytest.mark.parametrize('settings', ['en', 'ru'], indirect=True)
@pytest.mark.parametrize(('real_font', 'width'), [(9, 760), (9, 1100), (9, 1920), (14, 760)], indirect=['real_font'])
def test_every_section_fits_and_has_large_targets(real_font, settings, width):  # noqa: F811
    app, window, _ = settings
    view = window.settings_view
    window.resize(width, 640)
    view.report.set_open(True, animate=False)
    view.language_note.set_open(True, animate=False)
    view.source.choose('folder')
    for section in SECTIONS:
        view.open(section)
        wait(app, lambda: settled(view.pages.arrival, view.folder_reveal.openness))
        page = view.pages.pages[section]
        assert page.widget().width() <= page.viewport().width(), section
        shown = [w for kind in (QPushButton, QLineEdit, SwitchRow) for w in page.findChildren(kind) if w.isVisible()]
        small = [(section, w.accessibleName(), w.height()) for w in shown if w.height() < 44]
        assert shown and not small
        cut = [w.text() for w in shown if isinstance(w, QPushButton) and w.fontMetrics().horizontalAdvance(w.text()) > w.width() - 8]
        cut += [label.text() for label in page.findChildren(QLabel)
                if label.isVisible() and label.wordWrap() and label.height() < label.heightForWidth(label.width())]
        assert not cut, section
        button = view.rail.buttons[section]
        assert button.height() >= 44 and view.rail.viewport().rect().contains(button.mapTo(view.rail.viewport(), button.rect().center()))


def test_keyboard_alone_is_enough(real_font, settings):  # noqa: F811
    app, window, _ = settings
    view = window.settings_view
    first = view.rail.buttons['appearance']
    first.setFocus()
    QTest.keyClick(first, Qt.Key.Key_Down)
    assert view.rail.current == view.pages.current == 'files' and window.focusWidget() is view.rail.buttons['files']
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_End)
    assert view.pages.current == 'diagnostics' and window.focusWidget() is view.rail.buttons['diagnostics']
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Home)
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Down)
    # One Tab leaves the list, and what follows belongs to the open section, in reading order.
    seen = []
    for _ in range(4):
        QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
        seen.append(window.focusWidget())
    assert seen == [view.output_folder, view.browse_output, view.template, view.auto_number]
    QTest.keyClick(view.auto_number, Qt.Key.Key_Space)
    assert view.auto_number.isChecked()
    view.open('ffmpeg')
    app.processEvents()
    chosen = view.source.buttons['system']
    chosen.setFocus()
    QTest.keyClick(chosen, Qt.Key.Key_Right)
    assert view.source.current == 'folder' and window.focusWidget() is view.source.buttons['folder']
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
    assert window.focusWidget() is view.folder


def test_closing_details_never_leaves_the_focus_inside(settings):
    app, window, _ = settings
    view = window.settings_view
    view.open('gpu')
    view.report.set_open(True, animate=False)
    view.capabilities.setFocus()
    view.report.set_open(False)
    assert window.focusWidget() is view.report.button
    assert view.report.button.accessibleDescription() == 'Collapsed'
    wait(app, lambda: settled(view.report.reveal.openness))
    assert not view.capabilities.isVisible() and view.report.reveal.height() == 0
    QTest.keyClick(view.report.button, Qt.Key.Key_Space)
    assert view.capabilities.isVisible() and view.report.button.accessibleDescription() == 'Expanded'


def test_a_section_settles_without_moving_the_list(settings):
    app, window, _ = settings
    view = window.settings_view
    wait(app, lambda: settled(view.pages.arrival))
    pinned = [(button.mapTo(window, QPoint()), button.size()) for button in view.rail.buttons.values()]
    for target, side in (('gpu', 1), ('files', -1)):
        offsets, started = [], time.monotonic()
        view.open(target)
        # The label answers in the first frame.
        assert view.rail.buttons[target].isChecked()
        while not settled(view.pages.arrival):
            offsets.append(view.pages.pages[target].y() * side)
            app.processEvents()
            assert [(b.mapTo(window, QPoint()), b.size()) for b in view.rail.buttons.values()] == pinned
        elapsed = time.monotonic() - started
        assert offsets[0] > 0 and offsets == sorted(offsets, reverse=True) and min(offsets) >= 0
        assert view.pages.pages[target].y() == 0 and not view.pages.veil.isVisible()
        assert DURATION / 1000 * 0.8 <= elapsed <= DURATION / 1000 + 0.25


def test_details_open_below_their_control_and_can_be_interrupted(settings):
    app, window, _ = settings
    view = window.settings_view
    view.open('ffmpeg')
    wait(app, lambda: settled(view.pages.arrival))
    top = view.source.mapTo(window, QPoint())
    view.source.choose('folder')
    openness, heights = view.folder_reveal.openness, []
    while openness.value < 0.4:
        app.processEvents()
        heights.append(view.folder_reveal.height())
        assert view.source.mapTo(window, QPoint()) == top
    assert heights == sorted(heights)
    middle = openness.value
    view.source.choose('system')
    app.processEvents()
    assert 0 < openness.value <= middle
    wait(app, lambda: settled(openness))
    assert openness.value == 0 and not view.folder.isVisible() and view.folder_reveal.height() == 0


def test_fast_changes_end_in_one_clear_state(settings):
    app, window, _ = settings
    view = window.settings_view
    for section in SECTIONS * 4 + ['gpu']:
        view.open(section)
        QTest.qWait(5)
    wait(app, lambda: settled(view.pages.arrival))
    assert [key for key, page in view.pages.pages.items() if page.isVisible()] == ['gpu']
    assert [key for key, button in view.rail.buttons.items() if button.isChecked()] == ['gpu']
    wait(app, lambda: settled(*(button.lit for button in view.rail.buttons.values())))
    assert [key for key, button in view.rail.buttons.items() if button.lit.value] == ['gpu']


def test_reduced_motion_shows_every_change_at_once(settings):
    _app, window, _ = settings
    view = window.settings_view
    view.motion.choose('reduced')
    view.open('ffmpeg')
    assert settled(view.pages.arrival, view.rail.buttons['ffmpeg'].lit)
    assert view.pages.pages['ffmpeg'].y() == 0 and not view.pages.veil.isVisible()
    for source, opened in (('folder', 1.0), ('system', 0.0), ('bundled', 1.0)):
        view.source.choose(source)
        assert settled(view.folder_reveal.openness) and view.folder_reveal.openness.value == opened
    view.auto_number.click()
    assert view.auto_number.knob.value == 1.0


def test_choosing_ffmpeg_checks_it_once_and_is_saved(settings, tmp_path):
    _app, window, detected = settings
    view = window.settings_view
    view.open('ffmpeg')
    view.source.choose('folder')
    assert not detected, 'An empty folder is still the version of the system'
    view.folder.setFocus()
    QTest.keyClicks(view.folder, str(tmp_path))
    assert not detected, 'Nothing is checked while the path is being typed'
    QTest.keyClick(view.folder, Qt.Key.Key_Return)
    assert detected == [('external', str(tmp_path))]
    view.rail.buttons['ffmpeg'].setFocus()
    assert len(detected) == 1
    view.source.choose('bundled')
    assert detected[-1] == ('bundled', str(sidecar_directory()))
    view.source.choose('system')
    assert detected[-1] == ('external', '') and window.preferences().binary_directory == ''
    view.source.choose('folder')
    assert detected[-1] == ('external', str(tmp_path)) and view.folder.text() == str(tmp_path)
    saved = window.preferences()
    assert (saved.binary_mode, saved.binary_directory) == ('external', str(tmp_path))
    window.use_ffmpeg(tmp_path / 'other')
    assert detected[-1] == ('external', str(tmp_path / 'other')) and len(detected) == 5


def test_a_browsed_folder_is_checked_once(settings, tmp_path, monkeypatch):
    _app, window, detected = settings
    view = window.settings_view
    monkeypatch.setattr('media_wrapper.ui.flat_main_window.QFileDialog.getExistingDirectory', lambda *_: str(tmp_path))
    view.open('ffmpeg')
    view.source.choose('folder')
    view.folder.setFocus()
    view.browse_button.click()
    view.folder.editingFinished.emit()
    assert detected == [('external', str(tmp_path))]


def test_another_ffmpeg_chosen_during_a_check_is_checked_too(settings, monkeypatch):
    _app, window, _ = settings
    monkeypatch.undo()
    window.settings_view.detect_requested.connect(window.detect)
    calls, controller = [], window.controller

    def detect(mode, directory):
        if 'detect' not in controller.calls:
            controller.generation += 1
            controller.calls['detect'] = None
            calls.append((mode, directory))

    controller.detect = detect
    window.detect()
    window.detect()
    window.settings_view.source.choose('bundled')
    assert calls == [('external', None)]
    for _ in range(2):
        controller.calls.pop('detect', None)
        controller.changed.emit()
    assert calls == [('external', None), ('bundled', str(sidecar_directory()))]


def test_saved_choices_are_shown_and_survive_unchanged(settings):
    app, _window, _ = settings
    stored = replace(WorkbenchPreferences(), theme='black', palette='amber', language='ru', motion='full', remember_window=False, auto_number=True,
                     output_folder='D:/Results', naming_template='{stem}_{index}', gpu_tests=False, gpu_device='/dev/dri/renderD129',
                     log_level='WARNING', binary_mode='bundled', binary_directory='D:/portable/bin', expert=True, route='settings')
    other = MainWindow(settings_service=SimpleNamespace(load=lambda: stored, warning='', save=lambda _: ''))
    current = other.preferences()
    for name in ('theme', 'palette', 'language', 'motion', 'remember_window', 'auto_number', 'output_folder', 'naming_template', 'gpu_tests',
                 'gpu_device', 'log_level', 'binary_mode', 'binary_directory'):
        assert getattr(current, name) == getattr(stored, name), name
    view = other.settings_view
    assert view.source.current == 'bundled' and view.folder_reveal.opened
    # The device is asked for again as soon as the test is on, on any system, because it is saved.
    assert not view.device_reveal.opened
    view.test_gpu.click()
    assert view.device_reveal.opened
    other.close()
    app.processEvents()


def test_the_list_tells_the_current_values(settings):
    _app, window, _ = settings
    view = window.settings_view
    buttons = view.rail.buttons
    window.controller.binaries = None
    window.render()
    assert buttons['ffmpeg'].summary == 'Not found' and buttons['ffmpeg'].problem
    window.controller.binaries = Binaries(Path('D:/tools/ffmpeg'), Path('D:/tools/ffprobe'),
                                          'ffmpeg version 2025-07-01-git-11d1b71c31 Copyright | ffprobe version 8')
    window.controller.capabilities = report(h264_nvenc=EncoderStatus.WORKING, hevc_nvenc=EncoderStatus.WORKING,
                                            h264_qsv=EncoderStatus.UNAVAILABLE)
    window.render()
    assert buttons['ffmpeg'].summary == '2025-07-01' and not buttons['ffmpeg'].problem
    assert buttons['gpu'].summary == 'NVIDIA' and view.gpu_note.text() == 'NVIDIA: H.264, HEVC'
    assert 'h264_qsv: Unavailable' in view.capabilities.toPlainText()
    window.controller.capabilities = report(h264_nvenc=EncoderStatus.UNAVAILABLE)
    window.render()
    assert buttons['gpu'].summary == view.gpu_state.text() == 'No encoder works here'
    view.theme.choose('dark')
    view.log_level.choose('DEBUG')
    view.output_folder.setText('D:/Results')
    assert [buttons[key].summary for key in ('appearance', 'files', 'updates', 'diagnostics')] == [
        'Dark, blood', 'Results', 'Version 3.1.1', 'Log: everything']
    assert buttons['files'].accessibleDescription() == 'Results'


def test_one_button_starts_and_cancels_the_check_and_keeps_the_focus(settings):
    app, window, _ = settings
    view = window.settings_view
    view.open('gpu')
    app.processEvents()
    view.show_capabilities(None, False, True)
    view.scan_button.setFocus()
    view.show_capabilities(None, True, True)
    assert view.cancel_scan.isVisible() and not view.scan_button.isVisible() and window.focusWidget() is view.cancel_scan
    view.show_capabilities(report(h264_amf=EncoderStatus.WORKING), False, True)
    assert view.scan_button.isVisible() and window.focusWidget() is view.scan_button


def test_a_wrong_template_is_explained_beside_the_field_and_not_used(settings):
    _app, window, _ = settings
    view = window.settings_view
    assert view.example.text() == 'For example: Recording_convert.mkv'
    view.template.setText('{date}')
    view.template.editingFinished.emit()
    assert view.example.property('validation') == 'error' and '{name}' in view.example.text()
    assert window.controller.defaults['template'] == '{name}_{operation}'
    view.template.setText('{name}-{index}')
    view.template.editingFinished.emit()
    assert view.example.text() == 'For example: Recording-1.mkv' and view.example.property('validation') == ''
    assert window.controller.defaults['template'] == '{name}-{index}'


def test_configure_ffmpeg_opens_its_section(settings):
    _app, window, _ = settings
    window.shell.set_page('workspace')
    window.ffmpeg_setup.click()
    assert window.shell.page == 'settings' and window.settings_view.pages.current == 'ffmpeg'


def colored(window, scheme):
    """The window, its style and the pixels behind the page use the colors of ``scheme``."""
    background = theme_colors(scheme)['background']
    corner = window.settings_view.mapTo(window, QPoint(2, window.settings_view.height() - 4))
    picture = window.grab()
    pixel = picture.toImage().pixelColor(corner * picture.devicePixelRatio())
    return window.property('themeResolved') == scheme and pixel.name().upper() == background


def test_touch_chooses_a_palette_and_the_window_stays_usable(settings):
    app, window, _ = settings
    view, device, wash = window.settings_view, QTest.createTouchDevice(), window.theme_wash
    view.theme.choose('dark')
    wait(app, lambda: settled(wash.growth))
    pinned = [button.mapTo(window, QPoint()) for button in view.palette_row.buttons.values()]
    card = view.palette_row.buttons['amber']
    touch(window, device, card.mapTo(window, card.rect().center()))
    assert view.palette_row.current == 'amber' and window.property('themeResolved') == 'amber-dark'
    assert wash.isVisible() and wash.origin.toPoint() == card.mapTo(window, card.rect().center())
    assert [button.mapTo(window, QPoint()) for button in view.palette_row.buttons.values()] == pinned
    # The picture of the old colors lies above the page and lets a press through.
    target = view.remember_window
    before = target.isChecked()
    touch(window, device, target.mapTo(window, target.rect().center()))
    assert target.isChecked() is not before
    wait(app, lambda: settled(wash.growth, card.ring))
    assert not wash.isVisible() and wash.picture is None and colored(window, 'amber-dark')
    assert [key for key, button in view.palette_row.buttons.items() if button.ring.value] == ['amber']


def test_new_colors_spread_from_the_control_and_settle(settings):
    app, window, _ = settings
    view, wash = window.settings_view, window.theme_wash
    view.theme.choose('light')
    wait(app, lambda: settled(wash.growth))
    view.theme.choose('black')
    started, sizes = time.monotonic(), []
    while not settled(wash.growth):
        sizes.append(wash.growth.value)
        app.processEvents()
    elapsed = time.monotonic() - started
    assert sizes == sorted(sizes) and 0 <= sizes[0] < 0.5 and max(sizes) <= 1
    assert WASH / 1000 * 0.8 <= elapsed <= WASH / 1000 + 0.35
    assert not wash.isVisible() and colored(window, 'blood-black')


def test_arrow_keys_choose_a_palette_and_keep_the_focus(settings):
    app, window, _ = settings
    view = window.settings_view
    view.theme.choose('dark')
    view.theme.buttons['dark'].setFocus()
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
    assert window.focusWidget() is view.palette_row.buttons['blood']
    # Back and forth through the rows, however many the width gives. The presses are faster than
    # the transition: every one starts from what is on the screen.
    names, columns = list(view.palette_row.buttons), view.palette_row.columns
    path = []
    for start in range(0, len(names), columns):
        row = names[start:start + columns]
        path += [(Qt.Key.Key_Down, row[0])] if start else []
        path += [(Qt.Key.Key_Right, name) for name in row[1:]] + [(Qt.Key.Key_Left, name) for name in row[-2::-1]]
    assert {name for _, name in path} | {names[0]} == set(names)
    for key, expected in path:
        QTest.keyClick(window.focusWidget(), key)
        assert view.palette_row.current == expected and window.focusWidget() is view.palette_row.buttons[expected]
        app.processEvents()
    assert window.theme_wash.isVisible()
    QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
    assert window.focusWidget() is view.language.buttons[view.language.current]
    wait(app, lambda: settled(window.theme_wash.growth))
    assert colored(window, f'{expected}-dark')


def test_without_motion_a_palette_changes_at_once(settings):
    _app, window, _ = settings
    view, wash = window.settings_view, window.theme_wash
    view.motion.choose('reduced')
    for theme, palette in (('light', 'rose'), ('black', 'graphite'), ('dark', 'ocean')):
        view.theme.choose(theme)
        view.palette_row.choose(palette)
        assert settled(wash.growth, view.palette_row.buttons[palette].ring) and not wash.isVisible()
        assert view.palette_row.buttons[palette].ring.value == 1.0 and colored(window, f'{palette}-{theme}')
    assert window.preferences().palette == 'ocean' and window.preferences().theme == 'dark'


def test_resizing_ends_the_change_of_colors(settings):
    app, window, _ = settings
    window.settings_view.palette_row.choose('forest')
    assert window.theme_wash.isVisible()
    window.resize(900, 640)
    app.processEvents()
    assert not window.theme_wash.isVisible() and settled(window.theme_wash.growth)
    # An open dialog gets the colors too, without a circle of its own.
    window.show_text('Messages', 'text')
    window.settings_view.palette_row.choose('rose')
    dialog = window._dialogs[-1]
    assert dialog.property('themeResolved') == window.property('themeResolved') and 'rose-' in dialog.property('themeResolved')
    dialog.close()
