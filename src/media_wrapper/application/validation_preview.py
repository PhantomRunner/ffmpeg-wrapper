"""Read-only validation result of one output and advice for a blocked one."""
from dataclasses import dataclass
from pathlib import Path

from media_wrapper.application.errors import normalize_error
from media_wrapper.domain.operations import PlanValidationError


@dataclass(frozen=True)
class FileValidation:
    source: Path | None
    destination: Path | None
    container: str
    operation: str
    streams: tuple[str, ...] = ()
    error: str = ''
    field: str = ''
    advice: str = ''
    warnings: tuple[str, ...] = ()
    commands: tuple[tuple[str, ...], ...] = ()

    @property
    def ready(self) -> bool:
        return not self.error


def blocked(source: Path, destination: Path | None, container: str, operation: str, error: Exception) -> FileValidation:
    cause = error
    while cause.__cause__ is not None:
        cause = cause.__cause__
    field = cause.code.value if isinstance(cause, PlanValidationError) else 'settings'
    advice = {
        'input': 'Select an existing source and inspect it again.',
        'output': 'Choose a new filename in an existing writable folder with the container extension.',
        'stream': 'Review the selected stream indices; select at least one supported stream.',
        'compatibility': 'Choose a compatible container or encoder, or explicitly omit the incompatible stream.',
        'option': 'Review encoder, quality, bitrate and format settings; check available encoders in Settings.',
        'settings': 'Review the reported setting and selected FFmpeg build, then validate again.',
    }[field]
    message = str(cause) if isinstance(cause, (ValueError, OSError)) else str(normalize_error('Validation', error))
    return FileValidation(source, destination, container, operation, error=message, field=field, advice=advice)
