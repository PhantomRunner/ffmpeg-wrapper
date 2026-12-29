"""A small set of exclusive answers with an explanation of the current one."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from media_wrapper.ui.theme.tokens import SPACING


class ChoiceRow(QWidget):
    changed = Signal(str)

    def __init__(self, title, choices, current, *, columns=0, parent=None):
        """``choices`` holds (key, label, explanation)."""
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACING // 2 + 2)
        heading = QLabel(title)
        heading.setProperty('role', 'fieldLabel')
        layout.addWidget(heading)
        self.grid = QGridLayout()
        self.grid.setSpacing(SPACING // 2)
        # Arrow keys move between buttons of an exclusive group; Tab leaves the row.
        self.group = QButtonGroup(self)
        self.buttons, self.explanations = {}, {}
        self.wanted, self.columns = columns or len(choices), 0
        for key, label, explanation in choices:
            button = self.make_button(key, label)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.setAccessibleName(f'{title}: {label}')
            button.setAccessibleDescription(explanation)
            self.group.addButton(button)
            self.buttons[key], self.explanations[key] = button, explanation
            button.toggled.connect(lambda checked, key=key: self._chosen(key) if checked else None)
        self._arrange(self.wanted)
        layout.addLayout(self.grid)
        self.explanation = QLabel()
        self.explanation.setProperty('role', 'fieldHelp')
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)
        self._current = None
        self.buttons[current].setChecked(True)

    def make_button(self, _key, label):
        button = QPushButton(label)
        button.setProperty('variant', 'segment')
        return button

    @property
    def current(self):
        return self._current

    def choose(self, key):
        self.buttons[key].setChecked(True)

    def _arrange(self, columns):
        if columns != self.columns:
            self.columns = columns
            for index, button in enumerate(self.buttons.values()):
                self.grid.addWidget(button, index // columns, index % columns)

    def possible_columns(self):
        return [columns for columns in range(self.wanted, 1, -1) if self.wanted % columns == 0]

    def _fit(self):
        """Use fewer columns when a large system font would cut a label."""
        widest, gap = max(button.sizeHint().width() for button in self.buttons.values()), self.grid.spacing()
        self._arrange(next((columns for columns in self.possible_columns() if columns * (widest + gap) - gap <= self.width()), 1))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, 'grid'):
            self._fit()

    def _chosen(self, key):
        first, self._current = self._current is None, key
        self.explanation.setText(self.explanations[key])
        self.explanation.setVisible(bool(self.explanations[key]))
        if not first:
            self.changed.emit(key)
