"""Cancellable recursive local imports; use on a worker, never the Qt event loop."""
import os
from dataclasses import dataclass
from pathlib import Path
from threading import Event


# Used only when a whole folder is added; an explicitly chosen file is always inspected.
MEDIA_EXTENSIONS = frozenset(
    '3g2 3gp aac ac3 aif aiff alac amr ape asf avi avif dts dv eac3 f4v flac flv gxf h264 h265 hevc ivf m2t m2ts m4a '
    'm4b m4v mj2 mka mkv mov mp2 mp3 mp4 mpe mpeg mpg mts mxf nut oga ogg ogm ogv opus qt rm rmvb tak tta ts vob w64 '
    'wav webm wma wmv wtv wv y4m'.split())


def is_media_name(name: str) -> bool:
    return Path(name).suffix[1:].lower() in MEDIA_EXTENSIONS


@dataclass(frozen=True)
class ImportResult:
    paths: tuple[Path, ...]
    errors: tuple[str, ...]
    skipped: int = 0


def discover_sources(paths: tuple[Path, ...], event: Event, *, recursive=True) -> ImportResult:
    found, errors, skipped = {}, [], 0
    for path in paths:
        if event.is_set():
            break
        try:
            path = path.expanduser().resolve(strict=True)
            if path.is_dir():
                for directory, dirs, files in os.walk(path, followlinks=False,
                                                       onerror=lambda error: errors.append(str(error))):
                    if event.is_set():
                        break
                    dirs[:] = sorted(d for d in dirs if not (Path(directory) / d).is_symlink()) if recursive else []
                    for name in sorted(files):
                        if event.is_set():
                            break
                        if not is_media_name(name):
                            skipped += 1
                            continue
                        candidate = Path(directory) / name
                        try:
                            if candidate.is_file():
                                found[candidate.resolve(strict=True)] = None
                        except OSError as error:
                            errors.append(f'{candidate}: {error}')
            elif path.is_file():
                found[path] = None
            else:
                errors.append(f'{path}: not a regular file or directory')
        except (OSError, RuntimeError) as error:
            errors.append(f'{path}: {error}')
    return ImportResult(tuple(found), tuple(errors), skipped)
