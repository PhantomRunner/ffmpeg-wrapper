"""Application entry point."""
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QSettings, Qt, QTimer, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from media_wrapper.application.settings_service import SettingsService
from media_wrapper.domain.workbench_preferences import WorkbenchPreferences
from media_wrapper.i18n import language, resolve_language, set_language, t
from media_wrapper.infrastructure import updates
from media_wrapper.infrastructure.app_paths import resolve_app_paths
from media_wrapper.infrastructure.diagnostics import configure_logging
from media_wrapper.infrastructure.history_repository import HistoryRepository
from media_wrapper.infrastructure.installation_guard import InstallationGuard
from media_wrapper.infrastructure.preset_repository import PresetRepository
from media_wrapper.infrastructure.settings_repository import SettingsRepository
from media_wrapper.infrastructure.single_instance import (
    InstanceServer,
    file_arguments,
    send_to_running,
    server_name,
)
from media_wrapper.ui.flat_main_window import MainWindow


def main() -> int:
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    app = QApplication(sys.argv)
    app.setApplicationName('MediaWrapper')
    from media_wrapper.infrastructure.process_environment import (
        initialize_external_processes,
    )
    initialize_external_processes()
    app.setWindowIcon(QIcon(str(Path(__file__).parent / 'resources' / 'icon.svg')))
    smoke_test = '--smoke-test' in sys.argv
    opened = file_arguments(sys.argv[1:])
    paths = instance = None
    try:
        paths = resolve_app_paths()
        instance = None if smoke_test else server_name(paths.data_dir)
        if instance and send_to_running(instance, opened):
            return 0
        diagnostics = configure_logging(paths)
    except OSError as error:
        diagnostics = configure_logging(None, str(error))
    guard = None
    try:
        guard = InstallationGuard()
        settings = SettingsService(SettingsRepository(paths.settings_file), WorkbenchPreferences) if paths else None
        # Every text is created in the chosen language, so it must be known before the window.
        set_language(resolve_language(settings.load().language if settings else 'system'))
        translator = QTranslator(app)  # Qt's own dialogs and standard buttons
        if translator.load(f'qtbase_{language()}', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(translator)
        window = MainWindow(diagnostic_status=diagnostics.status, settings_service=settings,
                            tools_dir=paths.data_dir / 'ffmpeg' if paths else None,
                            installation=updates.current_installation() if paths and not smoke_test else None,
                            updates_dir=paths.data_dir / 'updates' if paths else None,
                            layout_settings=QSettings('MediaWrapper', 'Workspace'),
                            history_repository=HistoryRepository(paths.data_dir / 'history.json') if paths else None,
                            preset_repository=PresetRepository(paths.config_dir / 'presets.json') if paths else None,
                            queue_storage=(paths.data_dir / 'queue.sqlite3', paths.data_dir / 'logs' / 'attempts') if paths else None)
        app.aboutToQuit.connect(window.controller.queue.close_store)
        app.aboutToQuit.connect(window.deleteLater)
        window.show()
        if instance:
            server = InstanceServer(instance, app)
            server.opened.connect(window.open_from_desktop)
            app.aboutToQuit.connect(server.close)
        if opened:
            QTimer.singleShot(0, lambda: window.open_from_desktop(opened))
        if smoke_test:
            def finish_smoke() -> None:
                if window.model.state.busy:
                    QTimer.singleShot(25, finish_smoke)
                    return
                app.exit(0 if window.binaries is not None else 2)
            QTimer.singleShot(25, finish_smoke)
        code = app.exec()
    finally:
        diagnostics.close()
        if guard:
            guard.close()
    if window.restart_command:
        try:
            updates.restart(window.restart_command)
        except OSError as error:
            QMessageBox.critical(None, 'MediaWrapper', t('Could not install the update. ({reason})', reason=error))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
