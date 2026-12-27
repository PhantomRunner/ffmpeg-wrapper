"""Publish the built packages as the GitHub release of the version in pyproject.toml.

A version that is already published is left alone, so every push to the main branch may
run this: a release appears only when the version has changed.
"""
import argparse
import re
import subprocess
from pathlib import Path

from distribution_common import project_version, sha256

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r'\d+\.\d+\.\d+(?P<candidate>(?:a|b|rc)\d+)?')
# The program looks for its update under these endings.
PACKAGES = ('-setup.exe', '.zip', '.AppImage', '.tar.gz')


def published(tag, run=subprocess.run):
    result = run(['gh', 'release', 'view', tag, '--json', 'tagName'], capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return True
    if 'not found' in result.stderr.lower():
        return False
    raise SystemExit(f'Cannot tell whether {tag} is published: {result.stderr.strip()}')


def collect_packages(directory, version):
    """One package of each kind with a matching checksum; anything else stops the release."""
    packages = []
    for ending in PACKAGES:
        found = sorted(directory.glob(f'MediaWrapper-{version}-*{ending}'))
        if len(found) != 1:
            raise SystemExit(f'Expected one MediaWrapper-{version}-*{ending}, found {len(found)}')
        packages += found
    lines = []
    for package in packages:
        digest = sha256(package)
        recorded = package.with_name(package.name + '.sha256').read_text(encoding='utf-8').split()
        if recorded != [digest, package.name]:
            raise SystemExit(f'{package.name} does not match the checksum from its build')
        lines.append(f'{digest}  {package.name}\n')
    sums = directory / 'SHA256SUMS.txt'
    sums.write_text(''.join(lines), encoding='utf-8', newline='\n')
    return [*packages, sums]


def release_command(root, version, commit, files):
    tag = f'v{version}'
    notes = root / '.github/release-notes' / f'{tag}.md'
    candidate = VERSION.fullmatch(version)['candidate']
    return ['gh', 'release', 'create', tag, '--target', commit, '--title', f'MediaWrapper {version}',
            *(['--notes-file', str(notes)] if notes.is_file() else ['--generate-notes']),
            # Installed programs update to the latest release and never to a candidate.
            '--prerelease' if candidate else '--latest', *map(str, files)]


def main(argv=None, *, root=ROOT, run=subprocess.run):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('packages', type=Path, help='Directory with the packages of both platforms')
    parser.add_argument('--commit', required=True, help='Commit the packages were built from')
    parser.add_argument('--tag', default='', help='Tag that started the run, if any')
    args = parser.parse_args(argv)
    version = project_version(root)
    if VERSION.fullmatch(version) is None:
        raise SystemExit(f'{version} is not a version such as 3.1.0 or 3.1.0rc1')
    tag = f'v{version}'
    if args.tag and args.tag != tag:
        raise SystemExit(f'The tag {args.tag} does not match the version {version} in pyproject.toml')
    if published(tag, run):
        print(f'{tag} is already published. Change the version in pyproject.toml to publish a new one.')
        return
    run(release_command(root, version, args.commit, collect_packages(args.packages, version)), check=True)
    print(f'Published {tag}')


if __name__ == '__main__':
    main()
