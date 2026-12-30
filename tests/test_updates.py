"""Updates of the program against a local server; GitHub is never contacted."""
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event

import pytest
from publish_release import collect_packages
from test_flat_workbench import flat_window  # noqa: F401
from test_operation_task import wait

from media_wrapper.infrastructure import updates
from media_wrapper.infrastructure.download import DownloadError, Package
from media_wrapper.infrastructure.updates import (
    RELEASES,
    Installation,
    Update,
    current_installation,
    download_update,
    find_update,
    prepare_restart,
    restart,
)

SETUP = 'MediaWrapper-3.2.0-Windows-x86_64-0123456789ab-setup.exe'
IMAGE = 'MediaWrapper-3.2.0-Linux-x86_64-0123456789ab.AppImage'
CONTENT = b'new program' * 1000
DIGEST = hashlib.sha256(CONTENT).hexdigest()


def release(version='3.2.0', **changes):
    assets = [{'name': name, 'size': len(CONTENT), 'digest': f'sha256:{DIGEST}',
               'browser_download_url': f'{RELEASES}/download/v{version}/{name}', **changes}
              for name in (IMAGE, SETUP, 'SHA256SUMS.txt')]
    return {'tag_name': f'v{version}', 'prerelease': False, 'assets': assets}


@pytest.fixture
def serve():
    servers = []

    def start(body, status=200):
        content = body if isinstance(body, bytes) else json.dumps(body).encode()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(status)
                self.send_header('Content-Length', str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f'http://127.0.0.1:{server.server_port}/{SETUP}'

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def installed(kind='installer', version='3.1.0', path=Path('program')):
    return Installation(version, kind, path)


@pytest.mark.parametrize(('kind', 'name'), [('installer', SETUP), ('appimage', IMAGE), ('manual', None)])
def test_newer_release_offers_the_package_for_this_kind_of_installation(serve, kind, name):
    update = find_update(installed(kind), (serve(release()),))
    assert update.version == '3.2.0' and update.page == f'{RELEASES}/tag/v3.2.0'
    if name is None:
        assert update.package is None
    else:
        assert update.package == Package('3.2.0', f'{RELEASES}/download/v3.2.0/{name}', len(CONTENT), DIGEST)


@pytest.mark.parametrize(('version', 'newer'), [
    ('3.1.9', True), ('3.2.0rc1', True), ('3.2.0', False), ('3.10.0', False), ('4.0.0', False)])
def test_only_a_newer_version_is_an_update(serve, version, newer):
    assert bool(find_update(installed(version=version), (serve(release()),))) == newer


@pytest.mark.parametrize('changes', [
    {'digest': None}, {'digest': 'md5:1'}, {'size': 0}, {'size': 10**12},
    {'browser_download_url': f'https://example.invalid/{SETUP}'},
], ids=['no digest', 'other digest', 'empty', 'huge', 'other address'])
def test_unverifiable_package_is_never_downloaded(serve, changes):
    assert find_update(installed(), (serve(release(**changes)),)).package is None


def test_description_in_the_release_is_enough_and_the_api_is_only_a_substitute(serve):
    unreachable, described, missing = 'http://127.0.0.1:9/api', serve(release()), serve(b'{}', 404)
    assert find_update(installed(), (described, unreachable)).package.sha256 == DIGEST
    assert find_update(installed(), (missing, serve(release()))).package.sha256 == DIGEST
    assert find_update(installed(), (missing, missing)) is None
    assert [url.split('/')[2] for url in updates.SOURCES] == ['github.com', 'api.github.com']


@pytest.mark.parametrize('body', [b'<html>', b'[]', b'{"tag_name": "v3.2.0"}'], ids=['page', 'list', 'no files'])
def test_damaged_description_is_reported_and_not_installed(serve, body):
    with pytest.raises(DownloadError, match='Could not check'):
        find_update(installed(), (serve(body), serve(release())))


@pytest.mark.parametrize(('kind', 'name'), [('installer', SETUP), ('appimage', IMAGE)])
def test_program_understands_the_description_made_when_publishing(tmp_path, serve, kind, name):
    for package in (SETUP, IMAGE, SETUP.replace('-setup.exe', '.zip'), IMAGE.replace('.AppImage', '.tar.gz')):
        (tmp_path / package).write_bytes(CONTENT)
        (tmp_path / f'{package}.sha256').write_text(f'{DIGEST}  {package}\n', encoding='utf-8')
    description = collect_packages(tmp_path, '3.2.0')[-1]
    update = find_update(installed(kind), (serve(description.read_bytes()),))
    assert update.package == Package('3.2.0', f'{RELEASES}/download/v3.2.0/{name}', len(CONTENT), DIGEST)


def test_missing_release_and_failed_checks(serve):
    assert find_update(installed(), (serve(b'{}', 404),)) is None
    for url in (serve(b'{}', 403), serve(b'not json'), serve(b'[]'), serve(b'{"tag_name": 3}'), 'http://127.0.0.1:9/none'):
        with pytest.raises(DownloadError, match='Could not check'):
            find_update(installed(), (url,))


def test_download_is_verified_reused_and_older_ones_are_removed(tmp_path, serve):
    folder, seen = tmp_path / 'updates', []
    folder.mkdir()
    (folder / 'MediaWrapper-3.1.0-old-setup.exe').write_bytes(b'old')
    (folder / f'{SETUP}.part').write_bytes(b'interrupted')
    package = Package('3.2.0', serve(CONTENT), len(CONTENT), DIGEST)
    file = download_update(package, folder, Event(), seen.append)
    assert file.read_bytes() == CONTENT and [path.name for path in folder.iterdir()] == [SETUP] and seen[-1] == 1
    offline = Package('3.2.0', f'http://127.0.0.1:9/{SETUP}', len(CONTENT), DIGEST)
    assert download_update(offline, folder, Event(), seen.append) == file
    file.write_bytes(b'damaged')
    with pytest.raises(DownloadError):
        download_update(offline, folder, Event(), seen.append)
    with pytest.raises(DownloadError, match='checksum'):
        download_update(Package('3.2.0', serve(b'x' * len(CONTENT)), len(CONTENT), DIGEST), folder, Event(), seen.append)
    assert not list(folder.iterdir())


def test_installer_gets_the_folder_and_waits_for_this_process(tmp_path):
    import os
    file, package = tmp_path / SETUP, Package('3.2.0', '', len(CONTENT), DIGEST)
    file.write_bytes(CONTENT)
    target = tmp_path / 'папка программы'
    assert prepare_restart(installed(path=target), package, file) == [
        str(file), '/SILENT', '/NOCANCEL', '/NORESTART', f'/UPDATE={os.getpid()}', f'/DIR={target}']
    file.write_bytes(b'changed later')
    with pytest.raises(DownloadError, match='changed'):
        prepare_restart(installed(path=target), package, file)
    assert not file.exists()


def test_appimage_is_replaced_in_one_step(tmp_path, monkeypatch):
    file, package = tmp_path / IMAGE, Package('3.2.0', '', len(CONTENT), DIGEST)
    file.write_bytes(CONTENT)
    program = tmp_path / 'apps' / 'MediaWrapper.AppImage'
    program.parent.mkdir()
    program.write_bytes(b'old program')
    assert prepare_restart(installed('appimage', path=program), package, file) == [str(program)]
    assert program.read_bytes() == CONTENT and list(program.parent.iterdir()) == [program]
    assert sys.platform == 'win32' or program.stat().st_mode & 0o100
    program.write_bytes(b'old program')
    monkeypatch.setattr(updates.os, 'replace', lambda *_: (_ for _ in ()).throw(PermissionError('read-only')))
    with pytest.raises(DownloadError, match='read-only'):
        prepare_restart(installed('appimage', path=program), package, file)
    assert program.read_bytes() == b'old program' and list(program.parent.iterdir()) == [program]


def test_restarted_program_does_not_inherit_the_old_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('APPIMAGE', 'old')
    monkeypatch.setenv('APPDIR', 'old')
    script, report = tmp_path / 'program.py', tmp_path / 'report.json'
    script.write_text('import json, os, sys; json.dump(dict(os.environ), open(sys.argv[1], "w"))', encoding='utf-8')
    started, popen = [], updates.subprocess.Popen
    monkeypatch.setattr(updates.subprocess, 'Popen', lambda *a, **k: started.append(popen(*a, **k)))
    restart([sys.executable, str(script), str(report)])
    assert started[0].wait(30) == 0
    environment = json.loads(report.read_text())
    assert environment['PYINSTALLER_RESET_ENVIRONMENT'] == '1' and not {'APPIMAGE', 'APPDIR'} & environment.keys()


def test_kind_of_installation(tmp_path, monkeypatch):
    program = tmp_path / 'app' / 'MediaWrapper'
    program.parent.mkdir()
    program.write_bytes(b'')
    info = program.parent / 'build-info.json'
    assert current_installation(str(program), {}) is None
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert current_installation(str(program), {}) is None
    info.write_text('{"version": "3.1.0"}', encoding='utf-8')
    assert current_installation(str(program), {}) == Installation('3.1.0', 'manual', program.parent)
    image = tmp_path / 'MediaWrapper.AppImage'
    image.write_bytes(b'')
    assert current_installation(str(program), {'APPIMAGE': str(image), 'APPDIR': str(tmp_path / 'app')}) == Installation(
        '3.1.0', 'appimage', image)
    other = {'APPIMAGE': str(image), 'APPDIR': str(tmp_path / 'other')}
    assert current_installation(str(program), other).kind == 'manual'
    (program.parent / 'unins000.exe').write_bytes(b'')
    assert current_installation(str(program), {}) == Installation('3.1.0', 'installer', program.parent)
    info.write_text('{"version": "unknown"}', encoding='utf-8')
    assert current_installation(str(program), {}) is None


@pytest.fixture
def updating(flat_window, monkeypatch, tmp_path):  # noqa: F811
    app, window = flat_window
    monkeypatch.setattr('media_wrapper.ui.updates.find_update', lambda _installation: update)
    monkeypatch.setattr('media_wrapper.ui.updates.download_update', lambda *_: file)
    package = Package('3.2.0', '', len(CONTENT), DIGEST)
    update, file = Update('3.2.0', package), tmp_path / SETUP
    file.write_bytes(CONTENT)
    window.updates.installation, window.updates.folder = installed(path=tmp_path / 'program'), tmp_path
    return app, window, window.updates


def test_update_waits_for_the_queue_and_restarts_after_the_window_closed(updating):
    app, window, state = updating
    assert not window.update_bar.isVisible()
    state.check()
    wait(app, lambda: state.state == 'ready')
    bar = window.update_bar
    assert bar.isVisible() and bar.install.isEnabled() and '3.2.0' in bar.label.text()
    window.controller.queue.running = True
    window.controller.changed.emit()
    assert not bar.install.isEnabled() and bar.install.toolTip()
    state.install()
    assert state.state == 'ready'
    window.controller.queue.running = False
    window.controller.changed.emit()
    bar.install.click()
    wait(app, lambda: not window.isVisible())
    assert window.restart_command[1] == '/SILENT' and not window.controller.busy


def test_later_hides_the_bar_on_every_page(updating):
    app, window, state = updating
    state.check()
    wait(app, lambda: state.state == 'ready')
    window.update_bar.later.click()
    for route in window.shell.widgets:
        window.shell.set_page(route)
        assert not window.update_bar.isVisible()
    assert state.state == 'ready' and window.restart_command is None


def test_archive_users_get_a_link_and_failures_stay_in_the_settings(updating, monkeypatch):
    app, window, state = updating
    messages = list(window.messages)
    monkeypatch.setattr('media_wrapper.ui.updates.find_update', lambda _installation: Update('3.2.0', None))
    state.check()
    wait(app, lambda: state.state == 'available')
    assert window.update_bar.page.isVisible() and not window.update_bar.install.isVisible()

    def fail(_installation):
        raise DownloadError('Could not check for updates. (offline)')

    monkeypatch.setattr('media_wrapper.ui.updates.find_update', fail)
    state.check()
    wait(app, lambda: state.state == 'failed')
    assert not window.update_bar.isVisible() and window.messages == messages
    assert 'offline' in window.update_settings.status.text() and window.update_settings.check.isEnabled()


def test_automatic_checks_can_be_turned_off(updating):
    _app, window, state = updating
    state.set_automatic(True)
    assert state.timer.isActive() and window.preferences().auto_update
    window.update_settings.automatic.click()
    assert not state.timer.isActive() and not window.preferences().auto_update


def test_nothing_is_checked_when_running_from_source(flat_window):  # noqa: F811
    _app, window = flat_window
    window.updates.check()
    assert window.updates.state == 'idle' and not window.updates.timer.isActive()
    window.shell.set_page('settings')
    assert not window.update_settings.isVisible()
