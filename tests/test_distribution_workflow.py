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


def test_only_main_or_a_version_tag_publishes_and_only_after_both_platforms_passed():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / '.github/workflows/distribution.yml').read_text(encoding='utf-8'), Loader=yaml.BaseLoader)
    assert workflow['permissions'] == {'contents': 'read'}
    assert [name for name, job in workflow['jobs'].items() if 'permissions' in job] == ['release']
    release = workflow['jobs']['release']
    assert release['if'] == ("github.event_name == 'push' && (github.ref == 'refs/heads/main' || "
                             "startsWith(github.ref, 'refs/tags/v'))")
    assert release['needs'] == ['linux', 'windows']
    assert release['concurrency'] == {'group': 'release', 'cancel-in-progress': 'false'}
    assert release['steps'][-1]['run'] == 'python3 scripts/publish_release.py packages --commit "$GITHUB_SHA" --tag "$TAG"'


def test_regular_ci_installs_the_pinned_verification_tools():
    root = Path(__file__).resolve().parents[1]
    workflow = yaml.load((root / '.github/workflows/tests.yml').read_text(), Loader=yaml.BaseLoader)
    assert any('packaging/test-requirements.txt' in step.get('run', '')
               for step in workflow['jobs']['test']['steps'])


def test_run_summary_names_failures_and_stuck_threads(tmp_path, capsys):
    from report_failures import main
    (tmp_path / 'reports').mkdir()
    (tmp_path / 'reports/pytest.log').write_text(
        '.....\nTimeout (0:02:00)!\nThread 0x01 (most recent call first):\n  File "worker.py", line 3 in run\n\n'
        'E   ValueError: 50% done\nE   ValueError: 50% done\nFAILED tests/test_a.py::test_one - ValueError\n', encoding='utf-8')
    (tmp_path / 'reports/build.log').write_text('everything is fine\n', encoding='utf-8')
    main([str(tmp_path / 'reports'), str(tmp_path / 'missing.log')])
    assert capsys.readouterr().out == (
        '::error title=pytest.log::FAILED tests/test_a.py::test_one - ValueError%0AE   ValueError: 50%25 done%0A'
        'Timeout (0:02:00)!%0AThread 0x01 (most recent call first):%0A  File "worker.py", line 3 in run\n')
