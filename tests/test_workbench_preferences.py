from dataclasses import replace

import pytest

from media_wrapper.application.settings_service import SettingsService
from media_wrapper.domain.workbench_preferences import WorkbenchPreferences
from media_wrapper.infrastructure.settings_repository import SettingsRepository


@pytest.mark.parametrize('page,route,operation', [(0, 'workspace', 'remux'), (1, 'workspace', 'remux'),
                                               (2, 'workspace', 'convert'), (3, 'workspace', 'compress'),
                                               (4, 'queue', 'remux'), (5, 'settings', 'remux')])
def test_legacy_settings_migrate_without_losing_supported_choices(page, route, operation):
    legacy = {'log_level': 'DEBUG', 'version': 1, 'binary_mode': 'external', 'binary_directory': '/custom/ffmpeg',
              'recent_destination': '/output', 'container': 'mp4', 'advanced': True, 'page': page, 'width': 900, 'height': 650}
    prefs = WorkbenchPreferences.from_dict(legacy)
    assert prefs.version == 2 and (prefs.route, prefs.operation) == (route, operation)
    assert (prefs.binary_directory, prefs.container, prefs.log_level) == ('/custom/ffmpeg', 'mp4', 'DEBUG')
    assert prefs.output_folder == '/output' and (prefs.width, prefs.height) == (900, 650)
    for change in ({'page': '5'}, {'expert': True}, {'recent_destination': 5}):
        with pytest.raises(ValueError):
            WorkbenchPreferences.from_dict(legacy | change)


def test_fields_of_an_older_release_are_read_and_not_written_again():
    payload = WorkbenchPreferences(theme='black').to_dict() | {'page': 3, 'advanced': True, 'recent_destination': None}
    assert WorkbenchPreferences.from_dict(payload) == WorkbenchPreferences(theme='black')


def test_preferences_roundtrip_unknown_versions_and_external_edits(tmp_path):
    path = tmp_path / 'settings.json'
    repository = SettingsRepository(path)
    service = SettingsService(repository)
    preferences = replace(service.load(), naming_template='{stem}_{operation}_{index}', auto_number=True,
                          output_folder=str(tmp_path), route='queue', gpu_device='/dev/dri/renderD128')
    assert service.save(preferences) is None
    assert service.load() == preferences
    original = path.read_bytes()
    repository.write({'version': 99})
    service.load()
    assert service.save(preferences) and path.read_text().strip() == '{\n  "version": 99\n}'
    path.write_bytes(original)
    service.load()
    path.write_text('{}')
    assert service.save(preferences) and path.read_text() == '{}'
