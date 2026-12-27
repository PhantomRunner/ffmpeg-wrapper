"""The FFmpeg download against a local server; the published archive itself is never fetched."""
import hashlib
import io
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event

import pytest

from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.infrastructure.download import DownloadError, Package
from media_wrapper.infrastructure.ffmpeg.installer import (
    WINDOWS_PACKAGE,
    install_ffmpeg,
    linux_command,
)


def archive(*names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as bundle:
        for name in names:
            bundle.writestr(name, f'content of {name}' * 2000)
    return data.getvalue()


ROOT = 'ffmpeg-9.1-essentials_build/'
GOOD = archive(ROOT + 'bin/ffmpeg.exe', ROOT + 'bin/ffprobe.exe', ROOT + 'bin/ffplay.exe', ROOT + 'LICENSE',
               ROOT + '../../escape.exe')


@pytest.fixture
def serve():
    servers = []

    def start(body, *, declared=None, cut=None):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body[:cut])

            def log_message(self, *_):
                pass

        server = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        digest = hashlib.sha256(declared or body).hexdigest()
        return Package('9.1', f'http://127.0.0.1:{server.server_port}/ffmpeg.zip', len(body), digest)

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_install_verifies_unpacks_and_is_reused(tmp_path, serve):
    package, seen = serve(GOOD), []
    tools = tmp_path / 'данные' / 'ffmpeg'
    folder = install_ffmpeg(tools, Event(), seen.append, package)
    assert folder == tools / 'ffmpeg-9.1' / 'bin'
    assert {path.relative_to(tools).as_posix() for path in tools.rglob('*') if path.is_file()} == {
        'ffmpeg-9.1/bin/ffmpeg.exe', 'ffmpeg-9.1/bin/ffprobe.exe', 'ffmpeg-9.1/LICENSE.txt'}
    assert seen == sorted(seen) and seen[-1] == 1
    unreachable = Package('9.1', 'http://127.0.0.1:9/none', 1, '')
    assert install_ffmpeg(tools, Event(), package=unreachable) == folder


@pytest.mark.parametrize(('body', 'options', 'message'), [
    (GOOD, {'declared': b'other'}, 'checksum'), (GOOD, {'cut': 500}, 'checksum|interrupted'),
    (archive(ROOT + 'bin/ffmpeg.exe'), {}, 'does not contain'), (b'not an archive', {}, 'damaged'),
], ids=['checksum', 'interrupted', 'incomplete', 'damaged'])
def test_bad_download_leaves_nothing_behind(tmp_path, serve, body, options, message):
    with pytest.raises(DownloadError, match=message):
        install_ffmpeg(tmp_path, Event(), package=serve(body, **options))
    assert not list(tmp_path.iterdir())


def test_cancelling_and_missing_network_are_reported(tmp_path, serve):
    event = Event()
    with pytest.raises(OperationCancelled):
        install_ffmpeg(tmp_path, event, lambda _fraction: event.set(), serve(GOOD * 1 + b'\0' * 600_000))
    with pytest.raises(DownloadError, match='internet'):
        install_ffmpeg(tmp_path, Event(), package=Package('9.1', 'http://127.0.0.1:9/none', 1, ''))
    assert not list(tmp_path.iterdir())


def test_published_package_is_pinned():
    assert WINDOWS_PACKAGE.url.startswith('https://github.com/GyanD/codexffmpeg/releases/download/')
    assert len(WINDOWS_PACKAGE.sha256) == 64 and WINDOWS_PACKAGE.version in WINDOWS_PACKAGE.url


@pytest.mark.parametrize(('release', 'command'), [
    ('ID=endeavouros\nID_LIKE=arch\n', 'sudo pacman -S ffmpeg'),
    ('NAME="Linux Mint"\nID=linuxmint\nID_LIKE="ubuntu debian"\n', 'sudo apt install ffmpeg'),
    ('ID=unknown\n', ''),
])
def test_linux_shows_the_command_of_the_distribution(tmp_path, release, command):
    path = tmp_path / 'os-release'
    path.write_text(release, encoding='utf-8')
    assert linux_command(path) == command
    assert linux_command(tmp_path / 'missing') == ''
