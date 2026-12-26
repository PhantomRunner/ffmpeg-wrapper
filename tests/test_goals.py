"""Goals of the simple screen: chosen settings, limits, and real encodes."""
import subprocess
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from test_workflow_presets import drafts_for

from media_wrapper.application.draft_service import prepare_draft, snapshot_draft
from media_wrapper.application.media_service import MediaService
from media_wrapper.application.task_queue import TaskQueue
from media_wrapper.domain.goals import (
    GoalError,
    apply_goal,
    clean_options,
    default_options,
    is_already_compact,
    main_video,
    plan_goal,
)
from media_wrapper.domain.media import MediaFile, MediaStream
from media_wrapper.domain.remux import Container
from media_wrapper.domain.tasks import TaskStatus


def recording(*, duration=60.0, size=None, codec='h264', dimensions=(2560, 1440), fps=60, audio=3, audio_codec='aac',
              pixel_format='yuv420p', container='matroska,webm', **video):
    streams = [MediaStream(0, 'video', codec, width=dimensions[0], height=dimensions[1], average_frame_rate=Fraction(fps),
                           pixel_format=pixel_format, bit_depth=10 if '10' in pixel_format else 8, **video)]
    streams += [MediaStream(i, 'audio', audio_codec, sample_rate=48000, channels=2) for i in range(1, audio + 1)]
    return MediaFile(Path('C:/clip.mkv') if Path('C:/').is_absolute() else Path('/clip.mkv'), container, duration,
                     size or int(40_000_000 / 8 * duration), tuple(streams))


def plan(goal, media, *, platform='win32', gpu=True, ordinal=0, **options):
    return plan_goal(goal, media, default_options() | options, platform=platform, gpu_available=gpu, audio_ordinal=ordinal)


def test_store_keeps_every_track_and_uses_the_gpu_only_when_it_works():
    result = plan('store', recording())
    assert result.container == Container.MATROSKA
    assert dict(result.tracks) == {0: 'libx265', 1: 'copy', 2: 'copy', 3: 'copy'}
    assert dict(result.settings)['hardware_mode'] == 'Prefer GPU'
    assert dict(plan('store', recording(), gpu=False).settings)['hardware_mode'] == 'CPU'
    qualities = [dict(plan('store', recording(), store_quality=q).settings)['crf'] for q in ('high', 'balanced', 'small')]
    assert qualities == sorted(qualities) and len(set(qualities)) == 3


@pytest.mark.parametrize(('platform', 'program', 'container', 'video', 'audio'), [
    ('linux', 'auto', Container.MOV, 'dnxhd', 'pcm_s24le'), ('win32', 'auto', Container.MOV, 'copy', 'pcm_s24le'),
    ('win32', 'other', Container.MP4, 'copy', 'copy'), ('win32', 'resolve-linux', Container.MOV, 'dnxhd', 'pcm_s24le'),
])
def test_editing_matches_the_program_and_platform(platform, program, container, video, audio):
    result = plan('edit', recording(), platform=platform, edit_program=program)
    assert result.container == container and dict(result.tracks) == {0: video, 1: audio, 2: audio, 3: audio}


def test_editing_warns_about_disk_space_and_offers_a_lighter_file():
    full = plan('edit', recording(), platform='linux').estimated_bytes
    light = plan('edit', recording(), platform='linux', edit_size='light').estimated_bytes
    # One minute of 1440p60 DNxHR SQ is several gigabytes.
    assert 3e9 < full < 6e9 and light < full / 2.5
    av1 = plan('edit', recording(codec='av1'))
    assert dict(av1.tracks)[0] == 'libx264' and not av1.copies_video


@pytest.mark.parametrize(('duration', 'limit', 'height'), [(20, '10', 1080), (60, '10', 540), (240, '10', 360), (600, '500', 1080)])
def test_chat_lowers_the_picture_before_it_falls_apart(duration, limit, height):
    result = plan('chat', recording(duration=duration), chat_limit=limit)
    settings = dict(result.settings)
    assert result.height == height
    assert settings['target_size_bytes'] <= int(limit) * 1_000_000
    assert sum(action != 'omit' for _, action in result.tracks) == 2


def test_chat_never_exceeds_what_is_useful_or_the_source():
    generous = plan('chat', recording(duration=20), chat_limit='2000')
    assert generous.estimated_bytes < 60_000_000
    small = plan('chat', recording(duration=600, size=30_000_000), chat_limit='500')
    assert small.estimated_bytes <= 30_000_000


def test_chat_copies_a_file_that_already_fits():
    media = recording(duration=20, size=8_000_000, dimensions=(1280, 720), audio=1)
    assert plan('chat', media).copies_video
    assert not plan('chat', replace(media, size_bytes=12_000_000)).copies_video


def test_chat_explains_impossible_requests():
    with pytest.raises(GoalError) as error:
        plan('chat', recording(duration=3600))
    assert error.value.code == 'too_long' and 1 <= error.value.values['minutes'] < 15
    with pytest.raises(GoalError, match='unknown_duration'):
        plan('chat', recording(duration=None, size=1))
    with pytest.raises(GoalError, match='no_video'):
        plan('store', replace(recording(), streams=(MediaStream(0, 'audio', 'mp3'),)))


def test_chat_uses_the_chosen_sound_track_and_portrait_size():
    result = plan('chat', recording(duration=20), ordinal=2)
    assert dict(result.tracks) == {0: 'libx264', 1: 'omit', 2: 'omit', 3: 'aac'}
    phone = recording(duration=20, dimensions=(1920, 1080), side_data=('{"rotation": -90}',), audio=1)
    settings = dict(plan('chat', phone).settings)
    assert settings['width'] < settings['height']


def test_compact_sources_and_saved_answers_are_recognised():
    assert is_already_compact(recording(codec='hevc', size=int(8_000_000 / 8 * 60)))
    assert not is_already_compact(recording())
    assert clean_options({'chat_limit': '50', 'store_quality': 'nonsense', 'extra': 1}) == default_options() | {'chat_limit': '50'}


@pytest.fixture(scope='module')
def clips(tmp_path_factory):
    from media_wrapper.infrastructure.ffmpeg.binary_resolver import resolve
    try:
        binaries = resolve()
    except (FileNotFoundError, RuntimeError) as error:
        pytest.skip(str(error))
    folder = tmp_path_factory.mktemp('клипы')
    inputs = ['-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=60:d=2', '-f', 'lavfi', '-i', 'sine=d=2', '-f', 'lavfi', '-i', 'sine=880:d=2']
    subprocess.run([str(binaries.ffmpeg), '-v', 'error', *inputs, '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / 'obs.mkv')],
                   check=True, timeout=30)
    # -display_rotation needs FFmpeg 6; older versions, as in Debian 11, turn this metadata into the same flag.
    for before, after in ((['-display_rotation', '90'], []), ([], ['-metadata:s:v:0', 'rotate=90'])):
        result = subprocess.run([str(binaries.ffmpeg), '-v', 'error', '-y', *before, '-i', str(folder / 'obs.mkv'), '-map', '0:v',
                                 '-map', '0:a:0', '-c', 'copy', *after, str(folder / 'phone.mp4')], timeout=30)
        if result.returncode == 0:
            break
    media = {path.stem: MediaService(binaries).inspect(path) for path in folder.iterdir()}
    assert main_video(media['phone']).display_size == (360, 640)
    return binaries, media


@pytest.mark.parametrize('source', ['obs', 'phone'])
@pytest.mark.parametrize(('goal', 'options'), [
    ('store', {}), ('edit', {'edit_program': 'resolve-linux'}), ('edit', {'edit_program': 'resolve'}),
    ('edit', {'edit_program': 'other'}), ('chat', {}), ('mp4', {}),
])
def test_goals_encode_verify_and_publish(clips, tmp_path, source, goal, options):
    app = QApplication.instance() or QApplication([])
    binaries, media = clips
    draft, (item,) = drafts_for(media[source])
    apply_goal(draft, item.id, plan(goal, media[source], gpu=False, **options), str(tmp_path))
    result = prepare_draft(snapshot_draft(draft), binaries)
    assert result.ready, result.items[0].validation.error
    queue = TaskQueue()
    record, = queue.add_many(tuple(entry.plan for entry in result.ready), binaries)
    queue.start()
    while queue.running:
        app.processEvents()
    assert record.status == TaskStatus.COMPLETED, record.failure_detail
    if goal == 'chat':
        assert record.result.size_bytes <= 10_000_000
