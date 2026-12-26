"""Queue commands shared by the Queue and Results views."""
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from media_wrapper.application.result_report import export_results
from media_wrapper.domain.tasks import TERMINAL
from media_wrapper.i18n import t


def handle_queue_action(window, action: str) -> bool:
    queue = window.controller.queue
    selected = window.queue_page.selected_records()
    record = selected[0] if len(selected) == 1 else None
    if action == 'stop':
        queue.stop_after_current()
    elif action in ('continue_on_error', 'stop_on_error'):
        queue.set_stop_on_error(action == 'stop_on_error')
    elif action in ('up', 'down'):
        if record is not None:
            queue.move_pending(record.id, -1 if action == 'up' else 1)
    elif action == 'remove':
        window.controller.remove_pending(selected)
    elif action == 'report':
        records = tuple(r for r in window.queue_page.filtered_records() if r.status in TERMINAL)
        name, _ = QFileDialog.getSaveFileName(window, 'Export filtered results to a new file',
                                              'media-results.json', 'JSON (*.json)',
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if name:
            window.controller.service('results export', lambda: export_results(Path(name), records),
                                      lambda path: window.show_notice(t('Exported results ({count}): {path}', count=len(records), path=path)))
    elif action in ('open_file', 'log'):
        if record is not None:
            path = record.log_path if action == 'log' else record.result.path if record.result is not None else None
            _open_file(window, path)
    else:
        return False
    return True


def _open_file(window, path: Path | None):
    if path is None or not path.is_file():
        window.show_notice(t('File is unavailable: {path}', path=path) if path else 'This job has no saved file for this action.')
    elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        window.show_notice(t('The system could not open {path}.', path=path))
