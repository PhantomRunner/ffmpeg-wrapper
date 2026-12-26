"""Parse CI YAML and check that both jobs invoke the reviewed local entry points."""
from pathlib import Path

import yaml


def test_distribution_workflow_uses_shared_native_commands_and_keeps_failure_reports():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / '.github/workflows/distribution.yml').read_text(), Loader=yaml.BaseLoader)
    assert workflow['on']['push']['branches'] == ['main', 'release/v*', 'codex/release-*']
    assert workflow['on']['push']['tags'] == ['v*']
    assert 'workflow_dispatch' in workflow['on']
    linux, windows = workflow['jobs']['linux'], workflow['jobs']['windows']
    assert linux['runs-on'] == 'ubuntu-24.04'
    assert windows['runs-on'] == 'windows-2022'
    assert any('./build.sh --output-dir dist/linux-x86_64' in step.get('run', '') for step in linux['steps'])
    assert any('scripts/build_windows.ps1' in step.get('run', '') for step in windows['steps'])
    for job in (linux, windows):
        uploads = [step for step in job['steps'] if step.get('uses') == 'actions/upload-artifact@v4']
        assert len(uploads) == 2
        assert uploads[0]['if'] == 'always()'
        assert 'reports/**' in uploads[0]['with']['path']
        assert all(step['with']['retention-days'] == '14' for step in uploads)
        assert 'success()' in uploads[1]['if']


def test_only_a_version_tag_publishes_and_only_after_both_platforms_passed():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / '.github/workflows/distribution.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    assert workflow['permissions'] == {'contents': 'read'}
    assert [name for name, job in workflow['jobs'].items() if 'permissions' in job] == ['release']
    release = workflow['jobs']['release']
    assert release['if'] == "startsWith(github.ref, 'refs/tags/v')"
    assert release['needs'] == ['linux', 'windows']
    command = release['steps'][-1]['run']
    assert '--prerelease' in command and '.github/release-notes/$GITHUB_REF_NAME.md' in command


def test_regular_ci_installs_the_pinned_verification_tools():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / '.github/workflows/tests.yml').read_text(), Loader=yaml.BaseLoader)
    assert any('packaging/test-requirements.txt' in step.get('run', '')
               for step in workflow['jobs']['test']['steps'])
