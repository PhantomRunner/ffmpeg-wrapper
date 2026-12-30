"""Validated desktop preferences. Settings of the first version are still read."""
from dataclasses import asdict, dataclass, field
from pathlib import Path

from media_wrapper.domain.goals import GOALS, clean_options, default_options
from media_wrapper.domain.operations import MediaOperation
from media_wrapper.domain.output_naming import draft_output_name
from media_wrapper.domain.remux import Container
from media_wrapper.i18n import LANGUAGES

THEMES = ('system', 'light', 'dark', 'black')
PALETTES = ('blood', 'petrol', 'ocean', 'forest', 'amber', 'rose', 'graphite')
DEFAULT_PALETTE = PALETTES[0]
# Fields of older documents that nothing reads any more.
_RETIRED = {'advanced', 'page', 'recent_destination'}
_VERSION_1 = _RETIRED | {'version', 'log_level', 'binary_mode', 'binary_directory', 'container', 'width', 'height'}


@dataclass(frozen=True)
class WorkbenchPreferences:
    version: int = 2
    log_level: str = 'INFO'
    binary_mode: str = 'external'
    binary_directory: str = ''
    container: str = 'matroska'
    width: int = 1280
    height: int = 800
    route: str = 'home'
    operation: str = 'remux'
    output_folder: str = ''
    naming_template: str = '{name}_{operation}'
    auto_number: bool = False
    remember_window: bool = True
    gpu_device: str = ''
    theme: str = 'system'
    palette: str = DEFAULT_PALETTE
    expert: bool = False
    language: str = 'system'
    motion: str = 'system'
    gpu_tests: bool = True
    auto_update: bool = True
    goal: str = 'store'
    goal_used: bool = False
    goal_options: dict[str, str] = field(default_factory=default_options)

    @classmethod
    def from_dict(cls, payload):
        if not isinstance(payload, dict):
            raise ValueError('Settings must be a JSON object')  # noqa: TRY004 - serialized data
        version = payload.get('version')
        if type(version) is not int:
            raise ValueError('Invalid settings version')
        values = asdict(cls())
        if version not in (1, 2) or payload.keys() - (_VERSION_1 if version == 1 else values.keys() | _RETIRED):
            raise ValueError('Unsupported settings version or unknown fields; preserve the original document')
        values.update((key, value) for key, value in payload.items() if key in values)
        if version == 1:
            page = payload.get('page', 0)
            if type(page) is not int:
                raise ValueError('Invalid page')
            values.update(version=2, route={4: 'queue', 5: 'settings'}.get(page, 'workspace'),
                          operation={2: 'convert', 3: 'compress'}.get(page, 'remux'),
                          output_folder=payload.get('recent_destination') or '')
        elif 'expert' not in payload:
            # Saved by a version that only had the editor: keep it one click away.
            values.update(route='home', expert=True)
        values['goal_options'] = clean_options(values['goal_options'])
        for key, allowed in (('log_level', ('DEBUG', 'INFO', 'WARNING', 'ERROR')), ('binary_mode', ('external', 'bundled')),
                             ('container', [container.value for container in Container]),
                             ('route', ('home', 'workspace', 'queue', 'results', 'settings')), ('theme', THEMES),
                             ('palette', PALETTES), ('language', ('system', *LANGUAGES)),
                             ('motion', ('system', 'full', 'reduced')), ('goal', GOALS)):
            if values[key] not in tuple(allowed):
                raise ValueError(f'Invalid {key}')
        for key, limit in (('binary_directory', 32768), ('output_folder', 32768), ('gpu_device', 32768), ('naming_template', 256)):
            if not isinstance(values[key], str) or '\x00' in values[key] or len(values[key]) > limit:
                raise ValueError(f'Invalid {key}')
        for key, low in (('width', 640), ('height', 480)):
            if type(values[key]) is not int or not low <= values[key] <= 8192:
                raise ValueError(f'Invalid {key}')
        for key in ('auto_number', 'remember_window', 'expert', 'gpu_tests', 'auto_update', 'goal_used'):
            if type(values[key]) is not bool:
                raise ValueError(f'Invalid {key}')
        draft_output_name(values['naming_template'], Path('source.mkv'), MediaOperation(values['operation']), 1, '.mkv')
        return cls(**values)

    def to_dict(self):
        return asdict(self)
