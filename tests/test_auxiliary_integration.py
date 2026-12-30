"""Real FFmpeg coverage for mapping and verification of auxiliary streams."""
import subprocess
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from conftest import add_job
from test_operation_task import retry as add_retry
from test_operation_task import wait
from test_overhaul_processing import run_task

from media_wrapper.application.conversion_service import conversion_plan
from media_wrapper.application.diagnostic_service import diagnostic_snapshot
from media_wrapper.application.errors import ApplicationError
from media_wrapper.application.media_service import MediaService
from media_wrapper.application.operation_task import OperationTask
from media_wrapper.application.output_verification import (
    OutputSizeLimitError,
    verify_output,
)
from media_wrapper.application.task_queue import TaskQueue
from media_wrapper.domain.capabilities import EncoderStatus
from media_wrapper.domain.containers import CONTAINERS
from media_wrapper.domain.conversion import ConversionRequest
from media_wrapper.domain.operations import (
    MediaOperation,
    PreservationPolicy,
    StreamSelection,
)
from media_wrapper.domain.remux import Container
from media_wrapper.domain.tasks import TaskStatus
from media_wrapper.infrastructure.ffmpeg.binary_resolver import resolve
from media_wrapper.infrastructure.ffmpeg.encoders import list_encoders
from media_wrapper.infrastructure.ffmpeg.gpu_probe import (
    test_gpu_encoder as probe_gpu_encoder,
)
from media_wrapper.ui.flat_main_window import MainWindow


def ffmpeg_run(binaries, *args):
    result = subprocess.run([str(binaries.ffmpeg), '-v', 'error', '-nostdin', '-n', *map(str, args)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope='module')
def editing_sources(tmp_path_factory):
    try:
        binaries = resolve()
    except (FileNotFoundError, RuntimeError) as error:
        pytest.skip(str(error))
    if not {'libx264', 'aac'} <= list_encoders(binaries.ffmpeg, Event()):
        pytest.skip('The selected FFmpeg build needs libx264 and aac')
    directory = tmp_path_factory.mktemp('editing sources')
    paths = {name: directory / name for name in (
        'capture.mkv', 'timed.mp4', 'timed.mov', 'chaptered.mkv', 'combined.mp4',
    )}
    raw = paths['capture.mkv']
    ffmpeg_run(binaries, '-f', 'lavfi', '-i', 'testsrc2=s=160x96:r=24:d=1',
               '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=1',
               '-f', 'lavfi', '-i', 'sine=frequency=880:sample_rate=44100:duration=1',
               '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'libx264',
               '-preset', 'ultrafast', '-c:a', 'aac', '-metadata:s:a:0', 'language=eng',
               '-metadata:s:a:1', 'language=fra', raw)
    timed = ('-i', raw, '-map', '0', '-c', 'copy', '-timecode', '01:02:03:04')
    ffmpeg_run(binaries, *timed, paths['timed.mp4'])
    ffmpeg_run(binaries, *timed, paths['timed.mov'])
    ffmetadata = directory / 'chapters.ffmeta'
    ffmetadata.write_text(
        ';FFMETADATA1\ntitle=Editor export\n'
        '[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\ntitle=Intro\n'
        '[CHAPTER]\nTIMEBASE=1/1000\nSTART=500\nEND=1000\ntitle=Main\n', encoding='utf-8',
    )
    chaptered = ('-i', raw, '-f', 'ffmetadata', '-i', ffmetadata, '-map', '0', '-c', 'copy',
                 '-map_metadata', '1', '-map_chapters', '1')
    ffmpeg_run(binaries, *chaptered, paths['chaptered.mkv'])
    ffmpeg_run(binaries, *chaptered, '-timecode', '01:02:03:04', paths['combined.mp4'])
    return binaries, MediaService(binaries), paths


@pytest.mark.parametrize(('source', 'container'), [
    ('timed.mp4', Container.MP4), ('timed.mov', Container.MOV),
])
def test_compress_excludes_existing_timecode_without_regenerating_it(editing_sources, tmp_path, source, container):
    binaries, service, files = editing_sources
    media = service.inspect(files[source])
    assert [(s.kind, s.codec_tag) for s in media.streams][-1] == ('data', 'tmcd')
    destination = tmp_path / ('compressed' + CONTAINERS[container].extension)
    request = ConversionRequest(destination, container, ((0, 'libx264'), (1, 'copy'), (2, 'copy')),
                                operation=MediaOperation.COMPRESS, mode='quality', preset='ultrafast')

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert not record.partial_path.exists()
    assert [(s.kind, s.codec, s.sample_rate) for s in service.inspect(destination).streams] == [
        ('video', 'h264', None), ('audio', 'aac', 48000), ('audio', 'aac', 44100),
    ]


def test_tag_only_timecode_does_not_create_new_stream(editing_sources, tmp_path):
    binaries, service, files = editing_sources
    tagged = tmp_path / 'tags only.mkv'
    ffmpeg_run(binaries, '-i', files['capture.mkv'], '-map', '0:v', '-map', '0:a:0', '-c', 'copy',
               '-metadata:s:v:0', 'timecode=01:02:03:04', tagged)
    media = service.inspect(tagged)
    assert len(media.streams) == 2
    assert {key.lower(): value for key, value in media.streams[0].tags}['timecode'] == '01:02:03:04'
    request = ConversionRequest(tmp_path / 'remux.mp4', Container.MP4, ((0, 'copy'), (1, 'copy')),
                                operation=MediaOperation.REMUX)

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert [(s.kind, s.codec) for s in record.result.streams] == [('video', 'h264'), ('audio', 'aac')]


@pytest.mark.parametrize('metadata', list(PreservationPolicy))
@pytest.mark.parametrize(('operation', 'encoder'), [(MediaOperation.REMUX, 'copy'), (MediaOperation.CONVERT, 'libx264')])
def test_selected_timecode_survives_mov_muxing(editing_sources, tmp_path, metadata, operation, encoder):
    binaries, service, files = editing_sources
    media = service.inspect(files['combined.mp4'])
    timecode_index = next(s.index for s in media.streams if s.is_timecode)
    request = ConversionRequest(tmp_path / 'explicit.mov', Container.MOV,
                                ((0, encoder), (2, 'copy'), (timecode_index, 'copy')),
                                operation=operation, track_order=(2, 0, timecode_index), metadata_policy=metadata)

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    audio, video, timecode, chapter = record.result.streams
    assert (audio.kind, audio.sample_rate, video.kind, timecode.codec_tag) == ('audio', 44100, 'video', 'tmcd')
    assert dict(timecode.tags)['timecode'] == '01:02:03:04'
    assert (chapter.kind, chapter.codec, chapter.codec_tag) == ('data', 'bin_data', 'text')


@pytest.mark.parametrize(('source', 'container', 'metadata', 'chapters', 'chapter_track'), [
    ('chaptered.mkv', Container.MP4, 'preserve', 'preserve', True),
    ('combined.mp4', Container.MOV, 'preserve', 'preserve', True),
    ('combined.mp4', Container.MP4, 'preserve', 'strip', False),
    ('combined.mp4', Container.MP4, 'strip', 'preserve', True),
    ('combined.mp4', Container.MATROSKA, 'strip', 'preserve', False),
])
def test_chapters_and_metadata_are_independent(editing_sources, tmp_path, source, container, metadata, chapters,
                                               chapter_track):
    binaries, service, files = editing_sources
    media = service.inspect(files[source])
    assert [chapter.title for chapter in media.chapters] == ['Intro', 'Main']
    request = ConversionRequest(tmp_path / ('chapters' + CONTAINERS[container].extension), container,
                                ((0, 'libx264'), (1, 'copy'), (2, 'copy')),
                                metadata_policy=PreservationPolicy(metadata), chapter_policy=PreservationPolicy(chapters))

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    tracks = record.result.streams
    assert [stream.kind for stream in tracks[:3]] == ['video', 'audio', 'audio']
    assert [(s.kind, s.codec, s.codec_tag) for s in tracks[3:]] == (
        [('data', 'bin_data', 'text')] if chapter_track else []
    )
    if chapters == 'preserve':
        assert [(round(c.start, 1), round(c.end, 1)) for c in record.result.chapters] == [(0, .5), (.5, 1)]
        assert [chapter.title for chapter in record.result.chapters] == ['Intro', 'Main']
    else:
        assert record.result.chapters == ()
    tags = {key.lower(): value for key, value in record.result.tags}
    assert tags.get('title') == ('Editor export' if metadata == 'preserve' else None)


@pytest.mark.parametrize(('container', 'ranges', 'offset', 'expected'), [
    (Container.MP4, ((100, 300, 'A'), (500, 800, 'B')), 0, ((0, .5), (.5, .8))),
    (Container.MOV, ((150, 200, 'A'), (400, 500, 'B'), (600, 900, 'C')), .125,
     ((0, .275), (.275, .475), (.475, .775))),
    (Container.MP4, ((100, 300, None), (500, 800, None)), 0, ((.1, .5), (.5, None))),
    (Container.MOV, ((150, 500, 'A'),), 0, ((0, .35),)),
])
def test_quicktime_chapters_verify_representable_timing(editing_sources, tmp_path, container, ranges, offset, expected):
    binaries, service, files = editing_sources
    blocks = [f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\n' + (f'title={title}\n' if title else '')
              for start, end, title in ranges]
    metadata = tmp_path / 'ranges.ffmeta'
    metadata.write_text(';FFMETADATA1\n' + ''.join(blocks), encoding='utf-8')
    source = tmp_path / 'ranges.mkv'
    ffmpeg_run(binaries, '-i', files['capture.mkv'], '-f', 'ffmetadata', '-i', metadata, '-map', '0',
               '-map_chapters', '1', '-c', 'copy', '-output_ts_offset', offset, source)
    media = service.inspect(source)
    assert media.start_time == pytest.approx(offset, abs=.023)
    request = ConversionRequest(tmp_path / ('chapter ranges' + CONTAINERS[container].extension), container,
                                ((0, 'copy'), (1, 'copy'), (2, 'copy')), operation=MediaOperation.REMUX)

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert [chapter.title for chapter in record.result.chapters] == [title for _, _, title in ranges]
    durations = [(start, record.result.duration if end is None else end) for start, end in expected]
    assert [(c.start, c.end) for c in record.result.chapters] == [pytest.approx(pair, abs=.002) for pair in durations]


def test_copy_explicit_telemetry(editing_sources, tmp_path):
    binaries, service, files = editing_sources
    # One synthetic timed packet. The Debian 11 builder lacks the setts filter.
    payload = Path(__file__).parent / 'fixtures' / 'telemetry.mov'
    source = tmp_path / 'telemetry.mov'
    ffmpeg_run(binaries, '-i', files['capture.mkv'], '-i', payload,
               '-map', '0:v', '-map', '1:0', '-c', 'copy', '-tag:d', 'gpmd', source)
    telemetry = service.inspect(source)
    assert [(s.kind, s.codec_tag) for s in telemetry.streams][1:] == [('data', 'gpmd')]
    assert telemetry.streams[1].duration == 1
    request = ConversionRequest(tmp_path / 'telemetry.mp4', Container.MP4, ((0, 'copy'), (1, 'copy')),
                                operation=MediaOperation.REMUX)

    record = run_task(conversion_plan(telemetry, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert [(s.kind, s.codec_tag) for s in record.result.streams][1:] == [('data', 'gpmd')]
    assert record.result.streams[1].duration == 1


def test_unknown_data_is_rejected_if_selected_and_safe_to_omit(editing_sources, tmp_path):
    binaries, service, files = editing_sources
    payload = tmp_path / 'private.bin'
    payload.write_bytes(bytes(4))
    source = tmp_path / 'private.ts'
    ffmpeg_run(binaries, '-i', files['capture.mkv'], '-f', 'data', '-i', payload,
               '-map', '0:v', '-map', '1:0', '-c', 'copy', source)
    unknown = service.inspect(source)
    assert len(unknown.streams) == 2 and unknown.streams[1].kind in {'data', 'unknown'}
    request = ConversionRequest(tmp_path / 'private.mp4', Container.MP4, ((0, 'copy'), (1, 'copy')),
                                operation=MediaOperation.REMUX)
    rejected = run_task(conversion_plan(unknown, request), binaries)
    assert rejected.status == TaskStatus.FAILED
    assert 'stream 1' in rejected.failure_detail.lower() and 'unsupported' in rejected.failure_detail.lower()
    assert not rejected.commands and not request.destination.exists()

    omitted = run_task(conversion_plan(unknown, replace(request, tracks=((0, 'copy'),))), binaries)
    assert omitted.status == TaskStatus.COMPLETED, omitted.log
    assert [(s.kind, s.codec) for s in omitted.result.streams] == [('video', 'h264')]


def test_mp4_cover_art_and_chapters_keep_requested_audio_video_order(editing_sources, tmp_path):
    binaries, service, files = editing_sources
    cover = tmp_path / 'cover.png'
    ffmpeg_run(binaries, '-f', 'lavfi', '-i', 'color=red:s=64x64',
               '-frames:v', '1', '-threads:v', '1', '-update', '1', cover)
    source = tmp_path / 'with cover.mp4'
    ffmpeg_run(binaries, '-i', files['combined.mp4'], '-i', cover,
               '-map', '0:0', '-map', '0:1', '-map', '0:2', '-map', '1:0',
               '-c', 'copy', '-disposition:v:1', 'attached_pic', '-write_tmcd', '0', source)
    media = service.inspect(source)
    artwork = next(s for s in media.streams if s.is_artwork)
    request = ConversionRequest(tmp_path / 'reordered.mp4', Container.MP4,
                                ((0, 'copy'), (1, 'copy'), (2, 'copy'), (artwork.index, 'copy')),
                                track_order=(artwork.index, 2, 0, 1), operation=MediaOperation.REMUX)

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert [(s.kind, s.sample_rate, s.is_artwork) for s in record.result.streams] == [
        ('audio', 44100, False), ('video', None, False), ('audio', 48000, False),
        ('data', None, False), ('video', None, True),
    ]
    mov = replace(request, container=Container.MOV, destination=tmp_path / 'unsupported.mov')
    rejected = run_task(conversion_plan(media, mov), binaries)
    assert rejected.status == TaskStatus.FAILED
    assert 'artwork' in rejected.failure_detail.lower() and not rejected.commands


def test_mixed_input_batch_queue_preserves_requested_audio_order(editing_sources, tmp_path):
    app = QApplication.instance() or QApplication([])
    binaries, service, files = editing_sources
    request = ConversionRequest(tmp_path / 'placeholder.mkv', Container.MATROSKA,
                                ((0, 'copy'), (1, 'copy'), (2, 'copy')), track_order=(2, 0, 1))
    plans = tuple(conversion_plan(service.inspect(files[name]), replace(request, destination=tmp_path / f'{files[name].stem}.mkv'))
                  for name in ('capture.mkv', 'timed.mov'))
    queue = TaskQueue()
    records = queue.add_many(plans, binaries)
    queue.start()
    wait(app, lambda: not queue.running)

    assert len(records) == 2
    for record in records:
        assert record.status == TaskStatus.COMPLETED, record.log
        streams = service.inspect(record.result.path).streams
        assert [(s.kind, s.sample_rate, s.language) for s in streams] == [
            ('audio', 44100, 'fra'), ('video', None, None), ('audio', 48000, 'eng'),
        ]


@pytest.mark.parametrize('container', [Container.MP4, Container.MOV])
def test_auxiliary_input_two_pass_keeps_selected_streams(editing_sources, tmp_path, container):
    binaries, service, files = editing_sources
    media = service.inspect(files['combined.mp4'])
    tracks = ((0, 'libx264'), (2, 'aac'))
    expected = [('video', 'h264', None), ('audio', 'aac', 44100)]
    if container == Container.MOV:
        tracks += ((next(stream.index for stream in media.streams if stream.is_timecode), 'copy'),)
    request = ConversionRequest(tmp_path / ('limited' + CONTAINERS[container].extension), container, tracks,
                                operation=MediaOperation.COMPRESS, mode='target', target_size_bytes=115_000,
                                preset='ultrafast', deep_verify=True)

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert len(record.commands) == 2 and record.result.size_bytes <= 115_000
    assert [(s.kind, s.codec, s.sample_rate) for s in record.result.streams[:2]] == expected
    assert [s.codec_tag for s in record.result.streams[2:]] == (
        ['tmcd', 'text'] if container == Container.MOV else ['text']
    )


@pytest.mark.parametrize('cpu_fallback', [False, True])
def test_auxiliary_input_nvenc_or_authorized_fallback(editing_sources, tmp_path, monkeypatch, cpu_fallback):
    binaries, service, files = editing_sources
    if cpu_fallback:
        monkeypatch.setattr(OperationTask, '_gpu_failure', lambda *_: 'GPU runtime check failed in test')
    else:
        if 'h264_nvenc' not in list_encoders(binaries.ffmpeg, Event()):
            pytest.skip('The selected FFmpeg build has no NVIDIA H.264 encoder')
        gpu = probe_gpu_encoder(binaries.ffmpeg, 'h264_nvenc', Event())
        if gpu.status != EncoderStatus.WORKING:
            pytest.skip(gpu.detail)
    media = service.inspect(files['timed.mp4'])
    request = ConversionRequest(tmp_path / 'gpu.mp4', Container.MP4, ((0, 'h264_nvenc'), (1, 'copy')),
                                width=320, height=240, pixel_format='nv12')

    record = run_task(replace(conversion_plan(media, request), cpu_fallback=cpu_fallback), binaries)

    assert record.status == TaskStatus.COMPLETED, record.log
    assert ('libx264' if cpu_fallback else 'h264_nvenc') in record.command
    assert [(s.kind, s.codec) for s in record.result.streams] == [('video', 'h264'), ('audio', 'aac')]
    assert record.result.streams[0].pixel_format == 'yuv420p'


@pytest.mark.parametrize(('intended', 'actual', 'message'), [
    ((0, 1, 2), (0, 1), 'missing selected'),
    ((0, 1), (0, 1, 2), 'unexpected'),
    ((0, 1, 2), (0, 2, 1), 'sample rate'),
])
def test_audio_contract_rejects_wrong_real_muxed_output(editing_sources, tmp_path, monkeypatch, intended, actual,
                                                       message):
    binaries, service, files = editing_sources
    media = service.inspect(files['combined.mp4'])
    request = ConversionRequest(tmp_path / 'final.mp4', Container.MP4, tuple((index, 'copy') for index in intended),
                                operation=MediaOperation.REMUX)
    original_first_command = OperationTask._first_command

    def command_with_wrong_audio(task, plan):
        return original_first_command(task, replace(plan, streams=tuple(StreamSelection(index) for index in actual)))

    monkeypatch.setattr(OperationTask, '_first_command', command_with_wrong_audio)
    before_bytes = media.path.read_bytes()

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.FAILED
    assert message in record.failure_detail.lower()
    assert len(record.commands) == 1 and 'FFmpeg exit code: 0' in record.log
    assert 'Expected mapped streams' in record.log and 'Actual FFprobe streams' in record.log
    assert str(record.partial_path) in record.error
    assert not request.destination.exists() and media.path.read_bytes() == before_bytes
    staged = service.inspect(record.partial_path)
    assert sum(s.kind == 'audio' for s in staged.streams) == len(actual) - 1
    assert len(staged.chapters) == 2
    public = diagnostic_snapshot([record])['tasks'][0]
    private = diagnostic_snapshot([record], include_private=True)['tasks'][0]
    assert not {'source', 'destination', 'command', 'error', 'log'} & public.keys()
    assert private['log'] == record.log


@pytest.mark.parametrize('remaining_bytes', [0, 48])
def test_empty_or_truncated_output_is_preserved_and_not_published(editing_sources, tmp_path, monkeypatch,
                                                               remaining_bytes):
    binaries, service, files = editing_sources
    media = service.inspect(files['timed.mov'])
    request = ConversionRequest(tmp_path / 'final.mp4', Container.MP4, ((0, 'copy'), (1, 'copy')),
                                operation=MediaOperation.REMUX, deep_verify=True)
    original_verify = OperationTask._verify_publish

    def truncate_before_verification(task):
        with task.prepared.output.execution_path.open('r+b') as staged:
            staged.truncate(remaining_bytes)
        return original_verify(task)

    monkeypatch.setattr(OperationTask, '_verify_publish', truncate_before_verification)

    record = run_task(conversion_plan(media, request), binaries)

    assert record.status == TaskStatus.FAILED
    assert 'verification' in record.error.lower() and 'FFmpeg exit code: 0' in record.log
    assert record.partial_path.stat().st_size == remaining_bytes and not request.destination.exists()


def test_explicit_size_limit_rejects_valid_auxiliary_output(editing_sources, tmp_path):
    binaries, service, files = editing_sources
    media = service.inspect(files['combined.mp4'])
    request = ConversionRequest(tmp_path / 'staged.mp4', Container.MP4,
                                ((0, 'copy'), (1, 'copy'), (2, 'copy')), operation=MediaOperation.REMUX)
    plan = conversion_plan(media, request)
    record = run_task(plan, binaries)
    assert record.status == TaskStatus.COMPLETED, record.log
    output = service.inspect(request.destination)
    assert output.chapters and any(s.codec_tag == 'text' for s in output.streams)

    with pytest.raises(OutputSizeLimitError, match='Strict size limit') as failure:
        verify_output(replace(plan, target_size_bytes=output.size_bytes - 1), output)

    assert failure.value.actual_bytes == output.path.stat().st_size


def test_deep_verification_rejects_mkv_with_valid_headers_and_truncated_packets(editing_sources, tmp_path, monkeypatch):
    binaries, service, files = editing_sources
    media = service.inspect(files['chaptered.mkv'])
    request = ConversionRequest(tmp_path / 'truncated.mkv', Container.MATROSKA,
                                ((0, 'copy'), (1, 'copy'), (2, 'copy')),
                                operation=MediaOperation.REMUX, deep_verify=True)
    verify = OperationTask._verify_publish

    def truncate_packets(task):
        path = task.prepared.output.execution_path
        with path.open('r+b') as staged:
            staged.truncate(path.stat().st_size * 3 // 5)
        assert service.inspect(path).duration == pytest.approx(media.duration, abs=0.1)
        return verify(task)

    monkeypatch.setattr(OperationTask, '_verify_publish', truncate_packets)
    record = run_task(conversion_plan(media, request), binaries)
    assert record.status == TaskStatus.FAILED
    assert 'Full decode failed' in record.failure_detail
    assert record.partial_path.is_file() and not request.destination.exists()


@pytest.fixture
def recovery_window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MainWindow, 'detect', lambda self: None)
    layout_settings = QSettings(str(tmp_path / 'layout.ini'), QSettings.Format.IniFormat)
    window = MainWindow(layout_settings=layout_settings)
    window.show()
    app.processEvents()
    yield app, window
    window.controller.queue.cancel_all()
    wait(app, lambda: not window.controller.busy and not window.controller.queue.running)
    window.close()
    app.processEvents()


@pytest.mark.parametrize('modified', [False, True])
def test_retry_revalidates_unchanged_staged_media_without_encoding(editing_sources, tmp_path, monkeypatch,
                                                                  recovery_window, modified):
    app, window = recovery_window
    binaries, service, files = editing_sources
    window.controller.binaries = binaries
    media = service.inspect(files['combined.mp4'])
    request = ConversionRequest(tmp_path / 'final.mp4', Container.MP4, ((0, 'copy'), (1, 'copy')),
                                operation=MediaOperation.REMUX)
    inspect = MediaService.inspect
    temporary_failures = []

    def timeout_first_staged_probe(service, path, *args, **kwargs):
        if '.partial.' in path.name and not temporary_failures:
            temporary_failures.append(path)
            raise ApplicationError('FFprobe timed out', 'temporary failure') from subprocess.TimeoutExpired('ffprobe', 1)
        return inspect(service, path, *args, **kwargs)

    monkeypatch.setattr(MediaService, 'inspect', timeout_first_staged_probe)
    queue = window.controller.queue
    first = add_job(queue, conversion_plan(media, request), binaries)
    queue.start()
    wait(app, lambda: not queue.running)
    assert first.status == TaskStatus.FAILED
    assert len(first.commands) == 1 and first.recoverable_output is not None
    assert first.partial_path.is_file() and not request.destination.exists()
    if modified:
        with first.partial_path.open('ab') as staged:
            staged.write(b'x')
        retry = add_retry(queue, first, binaries)
    else:
        window.shell.set_page('queue')
        retry_button = window.queue_page.buttons['retry']
        wait(app, retry_button.isEnabled)
        retry_button.click()
        wait(app, lambda: len(queue.records) == 2 and not window.controller.busy)
        retry = queue.records[-1]

    queue.start()
    wait(app, lambda: not queue.running)

    assert not retry.commands
    if modified:
        assert retry.status == TaskStatus.FAILED
        assert 'changed' in retry.failure_detail and not request.destination.exists()
        assert first.partial_path.is_file()
    else:
        assert retry.status == TaskStatus.COMPLETED, retry.log
        assert request.destination.is_file() and not first.partial_path.exists()
        assert len(retry.result.chapters) == 2
