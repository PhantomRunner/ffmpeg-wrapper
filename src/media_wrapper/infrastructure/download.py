"""Download a published file and keep it only with the expected size and SHA-256."""
import hashlib
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from urllib.error import URLError
from urllib.request import Request, urlopen

from media_wrapper.domain.inspection import OperationCancelled
from media_wrapper.i18n import t

CHUNK = 262_144
_TIMEOUT = 30
# The packaged Linux program carries OpenSSL from Debian, which looks for certificates only
# where Debian keeps them. These are the same system bundles on other distributions.
_CERTIFICATES = ('/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt',
                 '/etc/ssl/ca-bundle.pem', '/etc/ssl/cert.pem')


@dataclass(frozen=True)
class Package:
    version: str
    url: str
    size: int
    sha256: str


class DownloadError(RuntimeError):
    """A download, checksum or archive problem the user can act on."""


def check_cancelled(event: Event) -> None:
    if event.is_set():
        raise OperationCancelled('Download cancelled.')


def secure_context():
    import ssl  # A problem with this library must not keep the program from starting.

    context = ssl.create_default_context()
    if sys.platform.startswith('linux') and not context.cert_store_stats()['x509_ca']:
        bundle = next((path for path in _CERTIFICATES if Path(path).is_file()), None)
        if bundle:
            context.load_verify_locations(bundle)
    return context


def open_url(url: str):
    # A generic client name: nothing about the user or their files leaves the computer.
    return urlopen(Request(url, headers={'User-Agent': 'MediaWrapper'}), timeout=_TIMEOUT, context=secure_context())


def file_digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def download(package: Package, target: Path, event: Event, progress: Callable[[float], None]) -> None:
    digest, received = hashlib.sha256(), 0
    try:
        with open_url(package.url) as response, target.open('xb') as stream:
            while chunk := response.read(CHUNK):
                check_cancelled(event)
                received += len(chunk)
                if received > package.size:
                    break
                digest.update(chunk)
                stream.write(chunk)
                progress(received / package.size)
    except (URLError, TimeoutError, ConnectionError) as error:
        reason = getattr(error, 'reason', error)
        raise DownloadError(t('The download was interrupted. Check the internet connection and try again. ({reason})',
                              reason=reason)) from error
    if received != package.size or digest.hexdigest() != package.sha256:
        raise DownloadError('The downloaded file does not match its published checksum, so it was discarded. Try again later.')
