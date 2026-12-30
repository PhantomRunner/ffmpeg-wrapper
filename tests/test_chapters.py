"""The chapters of the expert mode as a person uses them: touch, keyboard, reduced motion and interruptions."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_home import real_font  # noqa: F401 - shared pytest fixture
from test_settings_view import settings, settled, touch, wait  # noqa: F401 - shared pytest fixture

from media_wrapper.ui.widgets.motion import DURATION, set_motion

ROUTES = ['home', 'workspace', 'queue', 'results', 'settings']


@pytest.fixture
def expert(settings):  # noqa: F811
    app, window, _detected = settings
    window.shell.set_expert(True)
    window.shell.set_page('workspace')
    wait(app, lambda: settled(window.shell.chapters.marker.way, window.shell.stack.arrival))
    app.processEvents()
    return app, window


def pill(window):
    return window.shell.chapters.marker.rect().toRect()


def test_touch_opens_a_chapter_and_a_level(expert):
    app, window = expert
    device = QTest.createTouchDevice()
    shell, tabs = window.shell, window.inspector.tabs
    for route in ('queue', 'results', 'workspace'):
        button = shell.buttons[route]
        touch(window, device, button.mapTo(window, button.rect().center()))
        wait(app, lambda route=route: shell.page == route and settled(shell.chapters.marker.way, shell.stack.arrival))
        assert pill(window) == button.geometry()
        assert shell.stack.currentWidget().pos() == QPoint(0, 0) and shell.stack.veil.isHidden()
    touch(window, device, tabs.mapTo(window, tabs.tabRect(2).center()))
    wait(app, lambda: tabs.currentIndex() == 2 and settled(tabs.marker.way))
    assert tabs.marker.rect().toRect() == tabs.tabRect(2)


@pytest.mark.parametrize('settings', ['en', 'ru'], indirect=True)
@pytest.mark.parametrize('real_font', [9, 12], indirect=True)
def test_chapters_fit_the_smallest_window_and_are_large_enough(real_font, expert):  # noqa: F811
    app, window = expert
    window.resize(window.minimumWidth(), 700)
    window.shell.show_waiting(12)
    QTest.qWait(50)
    assert window.width() == window.minimumWidth()
    for button in window.shell.buttons.values():
        assert button.height() >= 44 and button.width() >= button.sizeHint().width(), window.shell.chapters.sizeHint()
    assert all(window.inspector.tabs.tabRect(index).height() >= 44 for index in range(3))


def test_keyboard_moves_between_chapters_and_levels(expert):
    app, window = expert
    shell = window.shell
    shell.buttons['home'].setFocus(Qt.FocusReason.TabFocusReason)
    for route in ROUTES[1:]:
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Right)
        assert shell.page == route and shell.buttons[route].hasFocus()
    QTest.keyClick(window, Qt.Key.Key_1, Qt.KeyboardModifier.AltModifier)
    tabs = window.inspector.tabs
    tabs.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(tabs, Qt.Key.Key_Right)
    assert tabs.currentIndex() == 1 and tabs.hasFocus()
    # A shortcut from inside a page must not leave the focus on something hidden or by chance chosen.
    window.sources.search.setFocus()
    QTest.keyClick(window.sources.search, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    assert shell.page == 'queue' and shell.buttons['queue'].hasFocus()


def test_the_marker_and_the_page_move_and_settle(expert):
    app, window = expert
    shell = window.shell
    names = {route: button.geometry() for route, button in shell.buttons.items()}
    start, end = shell.buttons['workspace'].geometry(), shell.buttons['results'].geometry()
    shell.buttons['results'].click()
    places, offsets = [pill(window).left()], [shell.stack.currentWidget().x()]
    while not settled(shell.chapters.marker.way, shell.stack.arrival):
        app.processEvents()
        places.append(pill(window).left())
        offsets.append(shell.stack.currentWidget().x())
    assert start.left() <= places[0] < end.left() and places == sorted(places) and places[-1] == end.left()
    assert 0 < offsets[0] <= 24 and offsets == sorted(offsets, reverse=True) and offsets[-1] == 0
    assert names == {route: button.geometry() for route, button in shell.buttons.items()}
    assert shell.chapters.marker.way.duration() == DURATION
    shell.buttons['workspace'].click()
    assert shell.stack.currentWidget().x() < 0  # The page of a chapter to the left comes from the left.


def test_an_interrupted_marker_continues_from_where_it_is(expert):
    app, window = expert
    shell = window.shell
    shell.buttons['settings'].click()
    wait(app, lambda: shell.chapters.marker.way.value > 0.3)
    before = pill(window)
    shell.buttons['home'].click()
    assert abs(pill(window).left() - before.left()) <= 2
    for route in (*ROUTES, 'queue'):
        shell.buttons[route].click()
    wait(app, lambda: settled(shell.chapters.marker.way, shell.stack.arrival))
    assert shell.page == 'queue' and pill(window) == shell.buttons['queue'].geometry()
    assert shell.stack.currentWidget() is window.queue_page and window.queue_page.isVisible()


def test_reduced_motion_changes_everything_at_once(expert):
    _app, window = expert
    set_motion('reduced')
    shell, inspector = window.shell, window.inspector
    inspector.tabs.setCurrentIndex(1)
    assert inspector.veil.isHidden() and inspector.tabs.marker.rect().toRect() == inspector.tabs.tabRect(1)
    shell.buttons['results'].click()
    assert pill(window) == shell.buttons['results'].geometry()
    assert shell.stack.currentWidget().pos() == QPoint(0, 0) and shell.stack.veil.isHidden()


@pytest.mark.parametrize('height', [600, 1000])
def test_levels_keep_what_they_share_in_place(expert, height):
    app, window = expert
    window.resize(1100, height)
    inspector = window.inspector
    shared = [inspector.heading, inspector.tabs, inspector.scope]
    if height == 1000:
        shared.append(inspector.groups['output'][0])
    places = []
    for level in (2, 1, 2, 1, 0):
        inspector.scroll.verticalScrollBar().setValue(50)
        inspector.tabs.setCurrentIndex(level)
        wait(app, lambda: settled(inspector.arrival))
        app.processEvents()
        places.append([widget.mapTo(window, QPoint(0, 0)) for widget in shared])
        inspector.scroll.verticalScrollBar().setValue(inspector.scroll.verticalScrollBar().maximum())
        assert inspector.tabs.isVisible() and inspector.tabs.mapTo(window, QPoint(0, 0)) == places[0][1]
    assert all(place[:3] == places[0][:3] for place in places)
    if height == 1000:  # The checkbox for numbers is not on the first level, so its box grows upwards.
        assert places[0] == places[1] == places[2] == places[3]


def test_an_empty_queue_shows_the_way_to_the_editor(expert):
    app, window = expert
    window.shell.set_page('queue')
    app.processEvents()
    queue = window.queue_page
    assert queue.open_editor.isVisible() and not queue.table.isVisible() and not queue.search.isEnabled()
    queue.open_editor.click()
    assert window.shell.page == 'workspace'


def test_the_queue_chapter_counts_unfinished_jobs(expert):
    _app, window = expert
    window.shell.show_waiting(2)
    assert window.shell.buttons['queue'].text() == 'Queue · 2'
    window.shell.show_waiting(0)
    assert window.shell.buttons['queue'].text() == 'Queue'
