"""Real progress semantics of the job table; no fabricated timing or percentages."""
from pathlib import Path

from PySide6.QtCore import Qt

from media_wrapper.domain.media import MediaFile, MediaStream
from media_wrapper.domain.operations import (
    MediaOperation,
    OperationPlan,
    OutputTarget,
    StreamSelection,
)
from media_wrapper.domain.progress import Progress
from media_wrapper.domain.remux import Container
from media_wrapper.domain.tasks import TaskRecord, TaskStatus
from media_wrapper.ui.models.tasks import TaskModel


def test_processing_unknown_progress_and_stable_selection():
    media = MediaFile(Path('source.wav'), streams=(MediaStream(0, 'audio', 'pcm_s16le'),))
    record = TaskRecord(OperationPlan(MediaOperation.REMUX, media, (StreamSelection(0),), OutputTarget(Path('out.mkv'), Container.MATROSKA)))
    model = TaskModel()
    model.update([record])
    assert model.data(model.index(0, 3), Qt.ItemDataRole.UserRole) is None
    assert 'Unknown' in model.data(model.index(0, 3))
    resets = []
    model.modelReset.connect(lambda: resets.append(True))
    record.progress = Progress(percent=37.5, speed=2.5, eta=12)
    record.status = TaskStatus.RUNNING
    model.update([record])
    assert not resets
    assert model.data(model.index(0, 3)) == '37.5%'
    assert model.data(model.index(0, 4)) == '2.50× / 12 s'
    assert model.data(model.index(0, 2)) == 'Running'
