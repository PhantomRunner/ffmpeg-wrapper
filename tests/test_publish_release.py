"""The release step with a stand-in for GitHub's command line; nothing is ever published here."""
import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from publish_release import RELEASES, ROOT, main, project_version

KINDS = ('Windows-x86_64-abc-setup.exe', 'Windows-x86_64-abc.zip', 'Linux-x86_64-abc.AppImage', 'Linux-x86_64-abc.tar.gz')


class GitHub:
    def __init__(self, published=(), error='release not found'):
        self.published, self.error, self.created = published, error, []

    def __call__(self, args, **_options):
        if args[:3] == ['gh', 'release', 'view']:
            known = args[3] in self.published
            return subprocess.CompletedProcess(args, 0 if known else 1, '', '' if known else self.error)
        assert args[:3] == ['gh', 'release', 'create']
        self.created.append(args[3:])
        return subprocess.CompletedProcess(args, 0, '', '')


@pytest.fixture
def project(tmp_path):
    def create(version, *, notes=True):
        (tmp_path / 'pyproject.toml').write_text(f'[project]\nversion = "{version}"\n', encoding='utf-8')
        folder = tmp_path / '.github/release-notes'
        folder.mkdir(parents=True)
        if notes:
            (folder / f'v{version}.md').write_text('What is new', encoding='utf-8')
        packages = tmp_path / 'packages'
        packages.mkdir()
        for kind in KINDS:
            package = packages / f'MediaWrapper-{version}-{kind}'
            package.write_bytes(kind.encode())
            # Windows writes its checksum files with CRLF.
            package.with_name(package.name + '.sha256').write_text(
                f'{hashlib.sha256(kind.encode()).hexdigest()}  {package.name}\n', encoding='utf-8', newline='\r\n')
        return packages
    return create


def publish(tmp_path, packages, github, *options):
    main([str(packages), '--commit', 'abc', *options], root=tmp_path, run=github)


def test_new_version_is_published_with_every_package_and_checksum(tmp_path, project):
    packages, github = project('3.1.0'), GitHub(published=('v3.0.0',))
    publish(tmp_path, packages, github)
    command, = github.created
    assert command[0] == 'v3.1.0' and command[command.index('--target') + 1] == 'abc'
    assert Path(command[command.index('--notes-file') + 1]).read_text(encoding='utf-8') == 'What is new'
    assert '--latest' in command and '--prerelease' not in command
    assert [Path(name).name for name in command[-6:]] == [
        *(f'MediaWrapper-3.1.0-{kind}' for kind in KINDS), 'SHA256SUMS.txt', 'update.json']
    sums = (packages / 'SHA256SUMS.txt').read_bytes()
    assert sums.count(b'\n') == 4 and b'\r' not in sums


def test_release_describes_its_packages_for_installed_programs(tmp_path, project):
    packages = project('3.1.0')
    publish(tmp_path, packages, GitHub())
    description = json.loads((packages / 'update.json').read_text(encoding='utf-8'))
    assert description['tag_name'] == 'v3.1.0' and description['prerelease'] is False
    assert description['assets'] == [{
        'name': f'MediaWrapper-3.1.0-{kind}', 'size': len(kind), 'digest': f'sha256:{hashlib.sha256(kind.encode()).hexdigest()}',
        'browser_download_url': f'{RELEASES}/download/v3.1.0/MediaWrapper-3.1.0-{kind}'} for kind in KINDS]


def test_published_version_is_left_alone(tmp_path, project, capsys):
    github = GitHub(published=('v3.1.0',))
    publish(tmp_path, project('3.1.0'), github)
    assert not github.created and 'already published' in capsys.readouterr().out


def test_candidate_is_a_prerelease_and_missing_notes_are_generated(tmp_path, project):
    github = GitHub()
    publish(tmp_path, project('3.2.0rc1', notes=False), github, '--tag', 'v3.2.0rc1')
    command, = github.created
    assert '--prerelease' in command and '--latest' not in command and '--generate-notes' in command


@pytest.mark.parametrize('problem', ['missing', 'changed', 'version', 'tag', 'offline'])
def test_nothing_is_published_when_something_is_wrong(tmp_path, project, problem):
    packages = project('3.1' if problem == 'version' else '3.1.0')
    package = packages / f'MediaWrapper-3.1.0-{KINDS[0]}'
    if problem == 'missing':
        package.unlink()
    elif problem == 'changed':
        package.write_bytes(b'other content')
    github = GitHub(error='HTTP 502' if problem == 'offline' else 'release not found')
    with pytest.raises(SystemExit):
        publish(tmp_path, packages, github, '--tag', 'v3.0.0' if problem == 'tag' else '')
    assert not github.created


def test_the_current_version_has_release_notes_and_a_changelog_entry():
    version = project_version(ROOT)
    assert (ROOT / f'.github/release-notes/v{version}.md').is_file()
    assert f'## {version}' in (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
