"""Distribution contracts; native binary execution is scripts/verify_distribution.py."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from media_wrapper.infrastructure import process_environment as environment
from media_wrapper.infrastructure import process_lifetime
from media_wrapper.infrastructure.ffmpeg import binary_resolver


def test_sidecar_location_is_next_to_frozen_executable(monkeypatch, tmp_path):
    executable = tmp_path / 'app ü space' / 'MediaWrapper.exe'
    monkeypatch.setattr(binary_resolver.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(binary_resolver.sys, 'executable', str(executable))
    assert binary_resolver.sidecar_directory() == executable.parent / 'ffmpeg/bin'
    assert not binary_resolver.sidecar_directory().exists()


def test_source_sidecar_is_explicit_and_missing_directory_does_not_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(binary_resolver.sys, 'frozen', False, raising=False)
    assert binary_resolver.sidecar_directory().name == 'bin'
    monkeypatch.setattr(binary_resolver.shutil, 'which', lambda *_: pytest.fail('Unexpected PATH fallback'))
    with pytest.raises(FileNotFoundError):
        binary_resolver.resolve('bundled', tmp_path / 'missing')


@pytest.mark.parametrize('original', [None, '/original/lib'])
def test_frozen_linux_children_restore_library_environment(monkeypatch, original):
    monkeypatch.setattr(environment.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(environment.sys, 'platform', 'linux')
    monkeypatch.setenv('LD_LIBRARY_PATH', '/frozen/lib')
    monkeypatch.delenv('LD_LIBRARY_PATH_ORIG', raising=False)
    if original:
        monkeypatch.setenv('LD_LIBRARY_PATH_ORIG', original)
    result = environment.external_environment()
    assert result.get('LD_LIBRARY_PATH') == original
    assert os.environ['LD_LIBRARY_PATH'] == '/frozen/lib'


@pytest.mark.parametrize('original', [None, '/host/lib'])
def test_frozen_watchdog_preserves_bundled_loader_until_external_exec(monkeypatch, original):
    monkeypatch.setattr(process_lifetime.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(process_lifetime.sys, 'platform', 'linux')
    monkeypatch.setenv('LD_LIBRARY_PATH', '/bundle/_internal')
    monkeypatch.delenv('LD_LIBRARY_PATH_ORIG', raising=False)
    if original:
        monkeypatch.setenv('LD_LIBRARY_PATH_ORIG', original)
    media_command = ['/usr/bin/ffprobe', '-version']
    arguments, watchdog_environment = process_lifetime.owned_process(media_command)
    assert arguments[0] == process_lifetime.sys.executable
    assert watchdog_environment['LD_LIBRARY_PATH'] == '/bundle/_internal'

    calls = []
    monkeypatch.setattr(process_lifetime, '_linux_run', lambda *args: calls.append(args))
    process_lifetime.child_entry(arguments)
    (parent, command, external), = calls
    assert parent == str(os.getpid())
    assert command == media_command
    assert external.get('LD_LIBRARY_PATH') == original
    assert os.environ['LD_LIBRARY_PATH'] == '/bundle/_internal'


def test_nonfrozen_environment_is_unchanged_copy(monkeypatch):
    monkeypatch.setattr(environment.sys, 'frozen', False, raising=False)
    assert environment.external_environment() == dict(os.environ)
    assert environment.external_environment() is not os.environ


def test_windows_dll_reset_and_internal_path_filter(monkeypatch, tmp_path):
    import ctypes
    monkeypatch.setattr(environment.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(environment.sys, 'platform', 'win32')
    internal = tmp_path / '_internal'
    external = tmp_path / 'ffmpeg/bin'
    monkeypatch.setattr(environment.sys, '_MEIPASS', str(internal), raising=False)
    monkeypatch.setenv('PATH', os.pathsep.join([str(internal), str(internal / 'Qt/bin'), str(external)]))
    calls = []
    monkeypatch.setattr(ctypes, 'windll', SimpleNamespace(kernel32=SimpleNamespace(SetDllDirectoryW=lambda arg: calls.append(arg) or 1)), raising=False)
    environment.initialize_external_processes()
    assert calls == [None]
    assert environment.external_environment()['PATH'] == str(external)
    monkeypatch.setattr(ctypes.windll.kernel32, 'SetDllDirectoryW', lambda _: 0)
    with pytest.raises(OSError):
        environment.initialize_external_processes()


def test_verifier_refuses_nonempty_directory_before_starting_qt(tmp_path):
    from media_wrapper.ui.installation_verification import verify_installation
    source = tmp_path / 'input.mkv'
    source.touch()
    output = tmp_path / 'out'
    output.mkdir()
    marker = output / 'keep.txt'
    marker.write_text('keep')
    with pytest.raises(ValueError, match='empty'):
        verify_installation(source, output)
    assert marker.read_text() == 'keep'


def test_bundle_recipe_has_no_ffmpeg_collection():
    root = Path(__file__).resolve().parents[1]
    text = (root / 'packaging/MediaWrapper.spec').read_text()
    assert 'COLLECT' in text and 'resources' in text
    assert 'ffmpeg' not in text.lower()
    assert 'shell=True' not in (root / 'scripts/build_distribution.py').read_text()


def test_windows_build_takes_libraries_only_from_python_and_windows(monkeypatch, tmp_path):
    import build_distribution
    monkeypatch.setattr(build_distribution.sys, 'platform', 'win32')
    monkeypatch.setenv('SYSTEMROOT', str(tmp_path / 'Windows'))
    monkeypatch.setenv('PATH', str(tmp_path / 'Git/mingw64/bin'))
    environment = build_distribution.build_environment(tmp_path / 'icon.ico')
    assert 'mingw64' not in environment['PATH'] and environment['PATH'].startswith(str(Path(sys.base_prefix) / 'DLLs'))


def test_installation_verifier_checks_real_operations_and_history(video_sample, tmp_path):
    import json
    import subprocess
    import sys
    _, plan = video_sample
    destination = tmp_path / 'fresh installation check'
    destination.mkdir()
    launcher = Path(__file__).resolve().parents[1] / 'packaging/launcher.py'
    result = subprocess.run([sys.executable, str(launcher), '--verify-install',
                             str(plan.media.path), str(destination)],
                            capture_output=True, text=True, timeout=45, check=False,
                            env=dict(os.environ, QT_QPA_PLATFORM='offscreen'))
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((destination / 'verification.json').read_text())
    assert report['tasks'] == ['Completed'] * 3
    assert report['outputs_verified'] and report['immutable_snapshots'] and report['history_persisted']
    assert report['secure_downloads']


def test_windows_icon_holds_a_drawing_for_every_size(tmp_path):
    from build_distribution import ICON_SIZES, write_windows_icon
    from PySide6.QtGui import QImageReader
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    target = tmp_path / 'app.ico'
    write_windows_icon(Path(__file__).resolve().parents[1] / 'src/media_wrapper/resources/icon.svg', target)
    reader = QImageReader(str(target))
    assert reader.imageCount() == len(ICON_SIZES)
    for index, size in enumerate(ICON_SIZES):
        assert reader.jumpToImage(index)
        image = reader.read()
        assert (image.width(), image.height()) == (size, size)
        # Transparent corners, and the light flap on the left against the dark right side.
        assert image.pixelColor(0, 0).alpha() < 128
        flap, side = (image.pixelColor(int(size * x), size // 2) for x in (.3, .9))
        assert flap.alpha() == side.alpha() == 255 and flap.lightness() > side.lightness() + 60
    del app
