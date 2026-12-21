"""Every text of the interface has a Russian translation that keeps its placeholders."""
import ast
import json
import re
from importlib.resources import files
from pathlib import Path

import pytest

from media_wrapper import i18n

SOURCE = Path(i18n.__file__).parent
CATALOGUE = json.loads(files('media_wrapper').joinpath('resources/locale/ru.json').read_text(encoding='utf-8'))
# Names that are the same in every language.
SAME = {'DaVinci', 'Discord Nitro Basic.', 'Discord Nitro.', 'Telegram.', 'is preserved'}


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
