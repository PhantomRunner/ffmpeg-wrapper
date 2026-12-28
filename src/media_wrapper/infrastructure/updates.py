"""Find, download and install a newer published version of MediaWrapper itself."""
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from threading import Event
from urllib.error import HTTPError

from media_wrapper.i18n import t
from media_wrapper.infrastructure.download import DownloadError, Package, download, file_digest, open_url
from media_wrapper.infrastructure.process_environment import external_environment

_REPOSITORY = 'PhantomRunner/ffmpeg-wrapper'
RELEASES = f'https://github.com/{_REPOSITORY}/releases'
# GitHub leaves pre-releases out of "latest", so nobody is updated to a candidate.
# The API answers 60 times an hour per address, which many people may share. Files of a release
# have no such limit, so the description among them comes first. A release made by hand has none.
SOURCES = (f'{RELEASES}/latest/download/update.json', f'https://api.github.com/repos/{_REPOSITORY}/releases/latest')
_LARGEST_REPLY = 2_000_000
_LARGEST_PACKAGE = 1_000_000_000
_VERSION = re.compile(r'(\d+)\.(\d+)\.(\d+)((?:a|b|rc)\d+)?')
_ENDINGS = {'installer': r'Windows-x86_64-[0-9a-f]+-setup\.exe', 'appimage': r'Linux-x86_64-[0-9a-f]+\.AppImage'}


@dataclass(frozen=True)
class Installation:
    """How this copy of the program was installed, which decides how it can be replaced."""
    version: str
    kind: str  # 'installer', 'appimage', or 'manual' for an extracted archive
    path: Path


@dataclass(frozen=True)
class Update:
    version: str
    package: Package | None  # None: only the release page can be offered

    @property
    def page(self) -> str:
        return f'{RELEASES}/tag/v{self.version}'


def _version_key(text: str) -> tuple[int, ...] | None:
    match = _VERSION.fullmatch(text)
    # A candidate comes before the final version with the same numbers.
    return (*map(int, match.group(1, 2, 3)), match[4] is None) if match else None


def current_installation(executable: str = sys.executable, environment: Mapping[str, str] = os.environ) -> Installation | None:
    """``None`` when the program runs from its source code."""
    if not getattr(sys, 'frozen', False):
        return None
    program = Path(executable).resolve()
    try:
        version = json.loads((program.parent / 'build-info.json').read_text(encoding='utf-8'))['version']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(version, str) or _version_key(version) is None:
        return None
    if (program.parent / 'unins000.exe').is_file():
        return Installation(version, 'installer', program.parent)
    image, mounted = environment.get('APPIMAGE'), environment.get('APPDIR')
    # Another AppImage that started this program leaves its own values in the environment.
    if image and mounted and program.is_relative_to(Path(mounted).resolve()):
        path = Path(image).resolve()
        if path.is_file() and os.access(path, os.W_OK) and os.access(path.parent, os.W_OK):
            return Installation(version, 'appimage', path)
    return Installation(version, 'manual', program.parent)


def _package(release: dict, version: str, kind: str) -> Package | None:
    if kind not in _ENDINGS:
        return None
    name = re.compile(rf'MediaWrapper-{re.escape(version)}-{_ENDINGS[kind]}')
    for asset in release['assets']:
        if not name.fullmatch(asset['name']):
            continue
        digest = re.fullmatch(r'sha256:([0-9a-f]{64})', asset.get('digest') or '')
        expected = f'{RELEASES}/download/v{version}/{asset["name"]}'
        if digest and asset['browser_download_url'] == expected and 0 < asset['size'] <= _LARGEST_PACKAGE:
            return Package(version, expected, asset['size'], digest[1])
    return None


def _latest_release(sources: tuple[str, ...]) -> dict | None:
    """Return the first answer, or ``None`` when no source knows a release."""
    for url in sources:
        try:
            with open_url(url) as response:
                reply = response.read(_LARGEST_REPLY + 1)
        except HTTPError as error:
            if error.code == 404:
                continue
            raise
        if len(reply) > _LARGEST_REPLY:
            raise ValueError('The reply is too long')
        return json.loads(reply)
    return None


def find_update(installation: Installation, sources: tuple[str, ...] = SOURCES) -> Update | None:
    try:
        release = _latest_release(sources)
        if release is None:  # Nothing but pre-releases has been published.
            return None
        version = release['tag_name'].removeprefix('v')
        latest, installed = _version_key(version), _version_key(installation.version)
        if latest is None or installed is None or latest <= installed or release.get('prerelease'):
            return None
        return Update(version, _package(release, version, installation.kind))
    except HTTPError as error:
        reason = f'HTTP {error.code}'
    except (OSError, HTTPException) as error:
        reason = getattr(error, 'reason', None) or error
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        reason = f'{type(error).__name__}: {error}'
    raise DownloadError(t('Could not check for updates. ({reason})', reason=reason))


def remove_downloads(folder: Path, keep: Path | None = None) -> None:
    for path in folder.glob('MediaWrapper-*'):
        if path != keep:
            try:
                path.unlink()
            except OSError:
                pass  # The installer may still be running; the next start tries again.


def download_update(package: Package, folder: Path, event: Event, progress: Callable[[float], None]) -> Path:
    """Return the verified package; one that was downloaded earlier is used again."""
    target = folder / package.url.rpartition('/')[2]
    folder.mkdir(parents=True, exist_ok=True)
    remove_downloads(folder, keep=target)
    if target.is_file():
        if file_digest(target) == package.sha256:
            return target
        target.unlink()
    if shutil.disk_usage(folder).free < package.size * 4:
        raise DownloadError('There is not enough free disk space for the update.')
    partial = target.with_name(target.name + '.part')
    try:
        download(package, partial, event, progress)
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def prepare_restart(installation: Installation, package: Package, file: Path) -> list[str]:
    """Return the command that has to run once this program has ended.

    An AppImage is replaced here, because the running program keeps using its old file.
    Windows cannot replace a running program, so there the installer does it afterwards.
    """
    try:
        if file_digest(file) != package.sha256:
            file.unlink()
            raise DownloadError('The downloaded update has changed on the disk, so it was discarded. Check for updates again.')
        if installation.kind == 'installer':
            return [str(file), '/SILENT', '/NOCANCEL', '/NORESTART', f'/UPDATE={os.getpid()}', f'/DIR={installation.path}']
        replacement = installation.path.with_name(f'.{installation.path.name}.new')
        try:
            shutil.copyfile(file, replacement)
            replacement.chmod(installation.path.stat().st_mode | 0o100)
            os.replace(replacement, installation.path)
        finally:
            replacement.unlink(missing_ok=True)
    except OSError as error:
        raise DownloadError(t('Could not install the update. ({reason})', reason=error)) from error
    return [str(installation.path)]


def restart(command: list[str]) -> None:
    environment = external_environment()
    for name in ('APPIMAGE', 'APPDIR', 'ARGV0', 'OWD'):
        environment.pop(name, None)
    # Otherwise the new program takes itself for a helper process of this one.
    environment['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    subprocess.Popen(command, env=environment, cwd=Path(command[0]).parent, stdin=subprocess.DEVNULL,
                     start_new_session=sys.platform != 'win32')
