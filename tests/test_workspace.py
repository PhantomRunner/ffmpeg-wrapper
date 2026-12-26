"""The processing settings stay usable in a narrow panel."""
import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize('operation_name', ['convert', 'compress'])
@pytest.mark.parametrize('width', [280, 320, 420])
def test_inspector_fits_narrow_panel(app, tmp_path, operation_name, width):
    from media_wrapper.domain.draft import DraftState
    from media_wrapper.domain.inspection import InspectionRecord, InspectionStatus
    from media_wrapper.domain.media import MediaFile, MediaStream
    from media_wrapper.domain.operations import MediaOperation
    from media_wrapper.ui.settings_inspector import ParameterField, SettingsInspector
    from media_wrapper.ui.theme import apply_theme
    from media_wrapper.ui.widgets.controls import ActionButton

    draft = DraftState(multiple_outputs=True)
    source_path = tmp_path / ('Long-recording-name-' * 9 + '.mkv')
    draft.add((source_path,))
    media = MediaFile(source_path, streams=(MediaStream(0, 'video', 'h264'), MediaStream(1, 'audio', 'aac')))
    draft.inspected(InspectionRecord(source_path, InspectionStatus.COMPLETED, media))
    draft.operation = MediaOperation(operation_name)
    view = SettingsInspector(progressive=True)
    apply_theme(view)
    view.resize(width, 500)
    view.show()

    try:
        for tab, page in enumerate(('Quick', 'Custom', 'Advanced')):
            view.tabs.setCurrentIndex(tab)
            for mode in ('quality', 'bitrate', 'target'):
                draft.patch('mode', mode)
                view.render(draft, named_presets={})
                view.output_preview.set_content(str(source_path.with_suffix('.mp4')), single_line=True)
                for _ in range(3):
                    app.processEvents()
                assert view.tabs.tabText(tab) == page
                assert view.width() == width
                body, viewport = view.scroll.widget(), view.scroll.viewport()
                context = f'{page}, {mode}: body {body.width()} px, viewport {viewport.width()} px'
                if view.scroll.horizontalScrollBar().maximum():
                    sections = {}
                    for name, (box, layout) in view.groups.items():
                        if not box.isVisible():
                            continue
                        children = [layout.itemAt(index).widget() for index in range(layout.count())]
                        widths = {}
                        for child in (child for child in children if child and child.isVisible()):
                            label = (child.label.text() if isinstance(child, ParameterField) else
                                     child.accessibleName() or child.metaObject().className())
                            widths[label] = (child.minimumSizeHint().width(), child.minimumWidth())
                        sections[name] = (box.minimumSizeHint().width(), widths)
                    pytest.fail(f'{context}; visible minimum widths {sections}')
                assert body.width() <= viewport.width(), context
                assert view.output_preview.isVisible()
                assert view.output_preview.toolTip() == str(source_path.with_suffix('.mp4'))
                fields = [view.intent_field, view.preset_field, *view.fields.values(), view.size_limit]
                for field in (field for field in fields if field.isVisible()):
                    assert field.geometry().right() < field.parentWidget().width()
                    assert field.control.geometry().right() < field.control.parentWidget().width()
                    for action in field.findChildren(ActionButton):
                        assert action.isVisible()
                        assert action.geometry().right() < action.parentWidget().width(), action.accessibleName()
                for action, _, _ in view._advanced_actions:
                    if action.isVisible():
                        assert action.geometry().right() < action.parentWidget().width(), action.accessibleName()
                output = view.groups['output'][0]
                assert output.geometry().right() < output.parentWidget().width()
    finally:
        view.close()
