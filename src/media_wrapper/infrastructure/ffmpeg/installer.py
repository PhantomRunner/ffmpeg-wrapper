"""Get a working FFmpeg: a pinned, checksummed Windows build or the Linux package command."""
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from threading import Event

from media_wrapper.infrastructure.download import CHUNK, DownloadError, Package, check_cancelled, download

# Updating FFmpeg means changing this entry in a reviewed release. The size and digest are
# those GitHub publishes for the asset, so a replaced or damaged file is never executed.
WINDOWS_PACKAGE = Package(
    '9.1', 'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip',
    119_467_219, 'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd',
)
_MEMBERS = {'bin/ffmpeg.exe': 'bin/ffmpeg.exe', 'bin/ffprobe.exe': 'bin/ffprobe.exe',
            'LICENSE': 'LICENSE.txt', 'README.txt': 'README.txt'}
_LARGEST_MEMBER = 400_000_000


def package_for_platform() -> Package | None:
    return WINDOWS_PACKAGE if sys.platform == 'win32' else None


def _extract(archive: Path, target: Path, event: Event) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            entries = {}
            for entry in bundle.infolist():
                _, _, relative = entry.filename.partition('/')
                if relative in _MEMBERS and entry.file_size <= _LARGEST_MEMBER:
                    entries[relative] = entry
            if not {'bin/ffmpeg.exe', 'bin/ffprobe.exe'} <= entries.keys():
                raise DownloadError('The downloaded archive does not contain FFmpeg and FFprobe.')
            for relative, entry in entries.items():
                # Destination names come from the fixed table, never from the archive.
                destination = target / _MEMBERS[relative]
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, destination.open('xb') as stream:
                    while chunk := source.read(CHUNK):
                        check_cancelled(event)
                        stream.write(chunk)
    except zipfile.BadZipFile as error:
        raise DownloadError('The downloaded archive is damaged. Try again.') from error


def install_ffmpeg(tools_dir: Path, event: Event, progress: Callable[[float], None] = lambda _fraction: None,
                   package: Package = WINDOWS_PACKAGE) -> Path:
    """Download, verify and unpack into the application's data folder; return the bin folder.

    Everything happens in a temporary neighbour and is renamed at the end, so an
    interrupted installation can never be mistaken for a complete one.
    """
    final = tools_dir / f'ffmpeg-{package.version}'
    if (final / 'bin' / 'ffmpeg.exe').is_file() and (final / 'bin' / 'ffprobe.exe').is_file():
        return final / 'bin'
    tools_dir.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(tools_dir).free < package.size * 4:
        raise DownloadError('There is not enough free disk space to install FFmpeg.')
    work = Path(tempfile.mkdtemp(prefix='.install-', dir=tools_dir))
    try:
        check_cancelled(event)
        archive = work / 'package.zip'
        download(package, archive, event, progress)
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
