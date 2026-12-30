from PySide6.QtCore import Qt
from PySide6.QtGui import QStandardItem
from PySide6.QtWidgets import QApplication
from shiboken6 import getAllValidWrappers
from test_draft import draft_pair

from media_wrapper.domain.capabilities import BuildCapabilities, CapabilityReport
from media_wrapper.domain.draft import EditScope
from media_wrapper.domain.operations import MediaOperation
from media_wrapper.domain.remux import Container
from media_wrapper.ui.settings_inspector import SettingsInspector


def test_mixed_field_edit_preserves_other_values_and_remux_has_no_encoder(tmp_path):
    app = QApplication.instance() or QApplication([])
    draft, (a, b) = draft_pair(tmp_path)
    draft.operation = MediaOperation.COMPRESS
    draft.patch('crf', 30, (a.id,))
    inspector = SettingsInspector()
    inspector.field_changed.connect(draft.patch)
    inspector.render(draft, None, {})
    quality = inspector.fields['crf'].control
    assert quality.value() == quality.minimum()
    inspector.fields['audio_bitrate'].control.setValue(192)
    assert a.options[draft.operation].request.crf == 30
    assert b.options[draft.operation].request.crf == 23
    container = inspector.fields['container'].control
    container.setCurrentIndex(container.findData(Container.MP4))
    assert a.options[draft.operation].request.container is Container.MP4
    draft.operation = MediaOperation.REMUX
    inspector.render(draft, None, {})
    assert inspector.fields['crf'].isHidden()
    assert inspector.fields['video_encoder'].isHidden()
    assert inspector.fields['hardware_mode'].isHidden()
    inspector.tabs.setCurrentIndex(1)
    assert inspector.groups['audio'][0].isHidden() and not inspector.groups['media'][0].isHidden()
    draft.scope = EditScope.SELECTED
    draft.selected_outputs = ()
    inspector.render(draft, None, {})
    assert not inspector.config.isEnabled()
    inspector.close()
    app.processEvents()


def test_stream_change_is_explicitly_per_file(tmp_path):
    app = QApplication.instance() or QApplication([])
    draft, (a, b) = draft_pair(tmp_path)
    draft.focus_output(b.id)
    inspector = SettingsInspector()
    seen = []
    inspector.streams_changed.connect(lambda item_id, tracks: seen.append((item_id, tracks)))
    inspector.render(draft, None, {})
    inspector.tracks.cellWidget(0, 1).setCurrentIndex(0)
    assert seen == [(b.id, ((3, 'omit'),))]
    assert a.options[draft.operation].request.tracks == ((0, 'copy'),)
    inspector.close()
    app.processEvents()


def test_list_rows_leave_no_python_wrappers_behind(tmp_path):
    """A wrapper of a removed row can later stand in for an event at the same address and crash the program."""
    app = QApplication.instance() or QApplication([])
    draft, _outputs = draft_pair(tmp_path)
    draft.operation = MediaOperation.COMPRESS
    inspector = SettingsInspector()
    inspector.render(draft, CapabilityReport(BuildCapabilities('', '', frozenset({'libx264', 'aac'})), ()), {})
    video, hardware = inspector.fields['video_encoder'].control, inspector.fields['hardware_mode'].control
    enabled = {combo.itemData(row): bool(combo.model().index(row, 0).flags() & Qt.ItemFlag.ItemIsEnabled)
               for combo in (video, hardware) for row in range(combo.count())}
    assert enabled['copy'] and enabled['libx264'] and not enabled['libx265']
    assert enabled['CPU'] and not enabled['GPU']
    assert not [wrapper for wrapper in getAllValidWrappers() if isinstance(wrapper, QStandardItem)]
    inspector.close()
    app.processEvents()
