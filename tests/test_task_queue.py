from dataclasses import replace

from PySide6.QtWidgets import QApplication
from conftest import add_job
from test_operation_task import retry, wait

from media_wrapper.application.task_queue import TaskQueue
from media_wrapper.domain.tasks import TaskStatus


def test_queue_failure_isolation_and_retry(sample):
    app = QApplication.instance() or QApplication([])
    binaries, plan = sample
    queue = TaskQueue()
    plan.output.path.write_bytes(b'existing')
    failed = add_job(queue, plan, binaries)
    next_plan = replace(plan, output=replace(plan.output, path=plan.output.path.with_name('second.mkv')))
    completed = add_job(queue, next_plan, binaries)
    seen = []
    queue.changed.connect(lambda: seen.append(tuple(r.status for r in queue.records)))
    queue.start()
    wait(app, lambda: not queue.running)
    assert failed.status == TaskStatus.FAILED and completed.status == TaskStatus.COMPLETED
    assert all(sum(s in (TaskStatus.RUNNING, TaskStatus.PREPARING) for s in states) <= 1 for states in seen)
    assert failed.error and completed.log
    plan.output.path.unlink()  # User resolves collision before retry.
    retried = retry(queue, failed, binaries)
    queue.start()
    wait(app, lambda: not queue.running)
    assert retried.status == TaskStatus.COMPLETED and retried.id != failed.id
    assert failed.status == TaskStatus.FAILED and failed.error


def test_cancel_pending_and_active_then_continue(sample):
    app = QApplication.instance() or QApplication([])
    binaries, plan = sample
    queue = TaskQueue()
    first = add_job(queue, plan, binaries)
    pending = add_job(queue, plan, binaries)
    third = add_job(queue, replace(plan, output=replace(plan.output, path=plan.output.path.with_name('third.mkv'))), binaries)
    queue.cancel(pending.id)
    queue.start()
    queue.cancel(first.id)
    wait(app, lambda: not queue.running)
    assert [r.status for r in queue.records] == [TaskStatus.CANCELLED, TaskStatus.CANCELLED, TaskStatus.COMPLETED]
    assert third.result is not None and not plan.output.path.exists()


def test_crashed_job_preserves_partial_and_next_job_runs(sample, monkeypatch):
    import sys

    from media_wrapper.application.operation_task import OperationTask
    app = QApplication.instance() or QApplication([])
    binaries, plan = sample
    queue = TaskQueue()
    first = add_job(queue, plan, binaries)
    second = add_job(queue, replace(plan, output=replace(plan.output, path=plan.output.path.with_name('after crash.mkv'))), binaries)
    original = OperationTask._prepare
    partial = plan.output.path.with_name('crash.partial.mkv')
    def prepare(task):
        if task.record is first:
            prepared = replace(plan, output=replace(plan.output, temporary_path=partial))
            return prepared, [sys.executable, '-c', "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b'partial'); sys.exit(7)", str(partial)]
        return original(task)
    monkeypatch.setattr(OperationTask, '_prepare', prepare)
    queue.start()
    wait(app, lambda: not queue.running)
    assert first.status == TaskStatus.FAILED and second.status == TaskStatus.COMPLETED
    assert 'exit code: 7' in first.log and first.partial_path.read_bytes() == b'partial'
    assert not plan.output.path.exists()
