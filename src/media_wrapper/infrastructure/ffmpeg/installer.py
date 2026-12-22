"""Get a working FFmpeg: a pinned, checksummed Windows build or the Linux package command."""
import hashlib
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from urllib.error import URLError
from urllib.request import Request, urlopen

from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.i18n import t

_CHUNK = 262_144
_TIMEOUT = 30


@dataclass(frozen=True)
class FFmpegPackage:
    version: str
    url: str
    size: int
    sha256: str


# Updating FFmpeg means changing this entry in a reviewed release. The size and digest are
# those GitHub publishes for the asset, so a replaced or damaged file is never executed.
WINDOWS_PACKAGE = FFmpegPackage(
    '9.1', 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip',
    119_467_219, 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd',
)
_MEMBERS = {'bin/ffmpeg.exe': 'bin/ffmpeg.exe', 'bin/ffprobe.exe': 'bin/ffprobe.exe',
            'LICENSE': 'LICENSE.txt', 'README.txt': 'README.txt'}
_LARGEST_MEMBER = 400_000_000


class InstallError(RuntimeError):
    """A download or archive problem the user can act on."""


def package_for_platform() -> FFmpegPackage | None:
    return WINDOWS_PACKAGE if sys.platform == 'win32' else None


def _check(event: Event) -> None:
    if event.is_set():
        raise OperationCancelled('FFmpeg download cancelled.')


def _download(package: FFmpegPackage, target: Path, event: Event, progress: Callable[[float], None]) -> None:
    digest, received = hashlib.sha256(), 0
    # A generic client name: nothing about the user or their files leaves the computer.
    request = Request(package.url, headers={'User-Agent': 'MediaWrapper'})
    try:
        with urlopen(request, timeout=_TIMEOUT) as response, target.open('xb') as stream:
            while chunk := response.read(_CHUNK):
                _check(event)
                received += len(chunk)
                if received > package.size:
                    break
                digest.update(chunk)
                stream.write(chunk)
                progress(received / package.size)
    except (URLError, TimeoutError, ConnectionError) as error:
        reason = getattr(error, 'reason', error)
        raise InstallError(t('The download was interrupted. Check the internet connection and try again. ({reason})',
                             reason=reason)) from error
    if received != package.size or digest.hexdigest() != package.sha256:
        raise InstallError('The downloaded file does not match its published checksum, so it was discarded. Try again later.')


def _extract(archive: Path, target: Path, event: Event) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            entries = {}
            for entry in bundle.infolist():
                _, _, relative = entry.filename.partition('/')
                if relative in _MEMBERS and entry.file_size <= _LARGEST_MEMBER:
                    entries[relative] = entry
            if not {'bin/ffmpeg.exe', 'bin/ffprobe.exe'} <= entries.keys():
                raise InstallError('The downloaded archive does not contain FFmpeg and FFprobe.')
            for relative, entry in entries.items():
                # Destination names come from the fixed table, never from the archive.
                destination = target / _MEMBERS[relative]
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, destination.open('xb') as stream:
                    while chunk := source.read(_CHUNK):
                        _check(event)
                        stream.write(chunk)
    except zipfile.BadZipFile as error:
        raise InstallError('The downloaded archive is damaged. Try again.') from error


def install_ffmpeg(tools_dir: Path, event: Event, progress: Callable[[float], None] = lambda _fraction: None,
                   package: FFmpegPackage = WINDOWS_PACKAGE) -> Path:
    """Download, verify and unpack into the application's data folder; return the bin folder.

    Everything happens in a temporary neighbour and is renamed at the end, so an
    interrupted installation can never be mistaken for a complete one.
    """
    final = tools_dir / f'ffmpeg-{package.version}'
    if (final / 'bin' / 'ffmpeg.exe').is_file() and (final / 'bin' / 'ffprobe.exe').is_file():
        return final / 'bin'
    tools_dir.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(tools_dir).free < package.size * 4:
        raise InstallError('There is not enough free disk space to install FFmpeg.')
    work = Path(tempfile.mkdtemp(prefix='.install-', dir=tools_dir))
    try:
        _check(event)
        archive = work / 'package.zip'
        _download(package, archive, event, progress)
        _extract(archive, work / 'files', event)
        if final.exists():
            # An incomplete folder from an older version of this procedure.
            final.rename(work / 'replaced')
        (work / 'files').rename(final)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return final / 'bin'


def linux_command(os_release: Path = Path('/etc/os-release')) -> str:
    """The distribution's own command; the application never runs a package manager."""
    values = {}
    try:
        for line in os_release.read_text(encoding='utf-8').splitlines():
            key, separator, value = line.partition('=')
            if separator:
                values[key] = value.strip().strip('"\'')
    except OSError:
        pass
    family = {values.get('ID', '').lower(), *values.get('ID_LIKE', '').lower().split()}
    for names, command in (
        ({'arch', 'endeavouros', 'manjaro', 'cachyos'}, 'sudo pacman -S ffmpeg'),
        ({'debian', 'ubuntu', 'linuxmint', 'pop'}, 'sudo apt install ffmpeg'),
        ({'fedora', 'rhel', 'centos'}, 'sudo dnf install ffmpeg-free'),
        ({'opensuse', 'suse', 'opensuse-tumbleweed', 'opensuse-leap'}, 'sudo zypper install ffmpeg'),
        ({'alpine'}, 'sudo apk add ffmpeg'), ({'void'}, 'sudo xbps-install -S ffmpeg'),
        ({'gentoo'}, 'sudo emerge media-video/ffmpeg'), ({'solus'}, 'sudo eopkg install ffmpeg'),
    ):
        if family & names:
            return command
    return ''
