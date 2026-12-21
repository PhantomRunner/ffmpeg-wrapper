"""Interface language. English source text is the key, so a missing entry stays readable."""
import json
from functools import lru_cache
from importlib.resources import files

LANGUAGES = ('en', 'ru')
_current = 'en'


@lru_cache(maxsize=len(LANGUAGES))
def catalogue(language: str) -> dict[str, str | list[str]]:
    if language == 'en':
        return {}
    source = files('media_wrapper').joinpath('resources', 'locale', f'{language}.json')
    return json.loads(source.read_text(encoding='utf-8'))


def resolve_language(preference: str) -> str:
    """An explicit choice, else the system language when it is available, else English."""
    if preference in LANGUAGES:
        return preference
    from PySide6.QtCore import QLocale
    names = [QLocale.system().name(), *QLocale.system().uiLanguages()]
    first = names[0].partition('_')[0].partition('-')[0].lower()
    if first not in LANGUAGES and len(names) > 1:
        first = names[1].partition('-')[0].lower()
    return first if first in LANGUAGES else 'en'


def set_language(language: str) -> None:
    global _current
    if language not in LANGUAGES:
        raise ValueError('Unsupported interface language')
    _current = language


def language() -> str:
    return _current


def t(text: str, **values: object) -> str:
    """Translate fixed text; fill {named} values after the lookup."""
    found = catalogue(_current).get(text, text)
    result = found if isinstance(found, str) else text
    return result.format(**values) if values else result


def tn(one: str, many: str, count: int, **values: object) -> str:
    """Translate a counted phrase. Russian needs three forms: 1 файл, 2 файла, 5 файлов."""
    forms = catalogue(_current).get(many)
    if isinstance(forms, list):
        tail, teens = count % 10, count % 100
        form = 0 if tail == 1 and teens != 11 else 1 if tail in (2, 3, 4) and teens not in (12, 13, 14) else 2
        text = forms[form]
    else:
        text = one if count == 1 else many
    return text.format(n=count, **values)


def number(value: float, digits: int = 0) -> str:
    """Decimal comma and thin group spaces in Russian, point and commas in English."""
    text = f'{value:,.{digits}f}'
    if _current == 'ru':
        text = text.translate({ord(','): '\u202f', ord('.'): ','})
    return text


def file_size(size: float) -> str:
    for limit, unit in ((1e9, 'GB'), (1e6, 'MB'), (1e3, 'KB')):
        if size >= limit * 0.9995:
            value = size / limit
            return f'{number(value, 0 if value >= 99.95 or unit == "KB" else 1)} {t(unit)}'
    return f'{number(size)} {t("bytes")}'


def duration(seconds: float) -> str:
    total = max(0, round(seconds))
    hours, minutes, rest = total // 3600, total % 3600 // 60, total % 60
    return f'{hours}:{minutes:02}:{rest:02}' if hours else f'{minutes}:{rest:02}'
