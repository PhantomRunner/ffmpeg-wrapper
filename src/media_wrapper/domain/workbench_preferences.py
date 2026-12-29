"""Version-2 workbench preferences, with lossless reads of version-1 choices."""
from dataclasses import asdict, dataclass, field

from media_wrapper.domain.goals import GOALS, clean_options, default_options
from media_wrapper.domain.operations import MediaOperation
from media_wrapper.domain.output_naming import draft_output_name
from media_wrapper.domain.preferences import Preferences
from media_wrapper.i18n import LANGUAGES


THEMES = ('system', 'light', 'dark', 'black')
PALETTES = ('blood', 'petrol', 'ocean', 'forest', 'amber', 'rose', 'graphite')
DEFAULT_PALETTE = PALETTES[0]


@dataclass(frozen=True)
class WorkbenchPreferences(Preferences):
    version: int = 2
    width: int = 1280
    height: int = 800
    page: int = 1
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
        from pathlib import Path
        if not isinstance(payload, dict):
            raise ValueError('Settings must be a JSON object')  # noqa: TRY004 - serialized data
        if type(payload.get('version')) is not int:
            raise ValueError('Invalid settings version')
        if payload['version'] == 1:
            legacy = Preferences.from_dict(payload)
            route = 'queue' if legacy.page == 4 else 'settings' if legacy.page == 5 else 'workspace'
            operation = {2: 'convert', 3: 'compress'}.get(legacy.page, 'remux')
            values = legacy.to_dict()
            values.update(version=2, route=route, operation=operation, output_folder=legacy.recent_destination or '')
            return cls(**values)
        if payload['version'] != 2 or set(payload) - set(asdict(cls())):
            raise ValueError('Unsupported settings version or unknown fields; preserve the original document')
        values = asdict(cls())
        values.update(payload)
        if 'expert' not in payload:
            # Saved by a version that only had the editor: keep it one click away.
            values.update(route='home', expert=True)
        values['goal_options'] = clean_options(values['goal_options'])
        legacy_keys = set(asdict(Preferences()))
        Preferences.from_dict({key: 1 if key == 'version' else values[key] for key in legacy_keys})
        if values['route'] not in ('home', 'workspace', 'queue', 'results', 'settings'):
            raise ValueError('Invalid page route')
        if values['theme'] not in THEMES:
            raise ValueError('Invalid theme')
        if values['palette'] not in PALETTES:
            raise ValueError('Invalid palette')
        if values['language'] not in ('system', *LANGUAGES):
            raise ValueError('Invalid language')
        if values['motion'] not in ('system', 'full', 'reduced'):
            raise ValueError('Invalid motion preference')
        if values['goal'] not in GOALS:
            raise ValueError('Invalid goal')
        operation = MediaOperation(values['operation'])
        for key in ('output_folder', 'gpu_device', 'naming_template'):
            if not isinstance(values[key], str) or '\x00' in values[key] or len(values[key]) > (256 if key == 'naming_template' else 32768):
                raise ValueError(f'Invalid {key}')
        for key in ('auto_number', 'remember_window', 'expert', 'gpu_tests', 'auto_update', 'goal_used'):
            if type(values[key]) is not bool:
                raise ValueError(f'Invalid {key}')
        draft_output_name(values['naming_template'], Path('source.mkv'), operation, 1, '.mkv')
        return cls(**values)
