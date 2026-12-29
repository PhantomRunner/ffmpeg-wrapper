"""Every text of the interface has a Russian translation that keeps its placeholders."""
import ast
import json
import re
from importlib.resources import files
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QTabBar,
    QWidget,
)

from media_wrapper import i18n

SOURCE = Path(i18n.__file__).parent
CATALOGUE = json.loads(files('media_wrapper').joinpath('resources/locale/ru.json').read_text(encoding='utf-8'))
# Names that are the same in every language.
SAME = {'DaVinci', 'Discord Nitro Basic.', 'Discord Nitro.', 'Telegram.', 'is preserved'}
# "_convert.mkv" is the end of a real file name in the example of the naming template.
NAMES = re.compile(r'MediaWrapper|GitHub|_convert\.mkv|FFmpeg|FFprobe|OBS|Discord|Telegram|DaVinci|Resolve|Premiere|Pro(Res)?\b|CapCut|Kdenlive|Linux|Windows|'
                   r'macOS|DNxHR|HEVC|AAC|FLAC|ALAC|PCM|Opus|Ogg|CRF|VAAPI|PATH|MKV|MOV|WAV|WebM|Matroska|QuickTime|AOM|SVT|FFV1|bin\b|'
                   r'English|DEBUG|INFO|WARNING|ERROR|CRITICAL|\w+_(nvenc|amf|qsv|vaapi|videotoolbox|ks|s16le|s24le|s32le|f32le)|'
                   r'lib\w+|ffv1|dnxhd|flac|alac|(ultra|super|very)?(fast|slow)(er)?|medium|yuv\w+|/dev/\S+|ffmpeg/bin|\bffmpeg\b|\{\w+\}|-\w+')


def literals():
    found = {}
    for path in sorted(SOURCE.rglob('*.py')):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('t', 'tn'):
                argument = node.args[node.func.id == 'tn']
                if isinstance(argument, ast.Constant):
                    found.setdefault((argument.value, node.func.id == 'tn'), f'{path.name}:{node.lineno}')
                elif isinstance(argument, ast.IfExp):
                    for part in (argument.body, argument.orelse):
                        if isinstance(part, ast.Constant):
                            found.setdefault((part.value, False), f'{path.name}:{node.lineno}')
    return found


def test_every_text_in_the_code_is_translated():
    texts = literals()
    assert len(texts) > 200
    missing = {text: place for (text, _), place in texts.items() if text not in CATALOGUE and text not in SAME}
    assert not missing
    wrong = [text for text, plural in texts if text in CATALOGUE and isinstance(CATALOGUE[text], list) != plural]
    assert not wrong


def test_translations_keep_placeholders_and_outer_spaces():
    for text, value in CATALOGUE.items():
        forms = value if isinstance(value, list) else [value]
        assert len(forms) in (1, 3) and all(forms), text
        for form in forms:
            assert sorted(re.findall(r'{\w*}', form)) == sorted(re.findall(r'{\w*}', text)), text
            assert (form[0] == ' ', form[-1] == ' ') == (text[0] == ' ', text[-1] == ' '), text


@pytest.fixture
def russian():
    previous = i18n.language()
    i18n.set_language('ru')
    yield
    i18n.set_language(previous)


@pytest.mark.parametrize(('count', 'expected'), [(1, '1 файл'), (2, '2 файла'), (5, '5 файлов'), (11, '11 файлов'),
                                                  (21, '21 файл'), (112, '112 файлов'), (0, '0 файлов')])
def test_russian_plural_forms(russian, count, expected):
    assert i18n.tn('{n} file', '{n} files', count) == expected


def test_language_follows_the_system_unless_chosen(monkeypatch):
    from PySide6.QtCore import QLocale
    monkeypatch.setattr(QLocale, 'system', staticmethod(lambda: QLocale(QLocale.Language.Russian)))
    assert i18n.resolve_language('system') == 'ru' and i18n.resolve_language('en') == 'en'
    monkeypatch.setattr(QLocale, 'system', staticmethod(lambda: QLocale(QLocale.Language.German)))
    assert i18n.resolve_language('system') == 'en' and i18n.resolve_language('ru') == 'ru'


def test_russian_window_has_no_english_left(russian, monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings

    from media_wrapper.ui.flat_main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MainWindow, 'detect', lambda self: None)
    window = MainWindow(layout_settings=QSettings(str(tmp_path / 'layout.ini'), QSettings.Format.IniFormat))
    window.show()
    window.render()
    app.processEvents()
    texts = {}
    for widget in window.findChildren(QWidget):
        if widget.objectName().startswith('Scroll') or widget.objectName().startswith('qt_'):
            continue
        shown = [widget.toolTip(), widget.accessibleName()]
        if isinstance(widget, (QLabel, QAbstractButton)):
            shown.append(widget.text())
        elif isinstance(widget, QGroupBox):
            shown.append(widget.title())
        elif isinstance(widget, QLineEdit):
            shown.append(widget.placeholderText())
        elif isinstance(widget, QComboBox):
            shown += [widget.itemText(index) for index in range(widget.count())]
        elif isinstance(widget, QTabBar):
            shown += [widget.tabText(index) for index in range(widget.count())]
        elif hasattr(widget, 'model') and callable(widget.model) and widget.model() is not None and hasattr(widget, 'horizontalHeader'):
            model = widget.model()
            shown += [str(model.headerData(column, Qt.Orientation.Horizontal) or '') for column in range(model.columnCount())]
        for text in shown:
            if re.search(r'[A-Za-z]{3,}', NAMES.sub('', text or '')):
                texts[text] = type(widget).__name__
    window.close()
    app.processEvents()
    # The hint about the language is shown in both languages on purpose.
    assert not {text: kind for text, kind in texts.items() if 'Перезапустите' not in text}
