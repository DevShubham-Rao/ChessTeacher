from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QSlider, QSpinBox, QWidget


class LabeledSlider(QWidget):
    """Title + slider + synced spin box + dynamic caption.

    `describe(value) -> str` (optional) produces the caption under the slider,
    e.g. an Elo band name. Values snap to `step`.
    """

    valueChanged = Signal(int)

    def __init__(
        self,
        title: str,
        minimum: int,
        maximum: int,
        step: int = 1,
        suffix: str = "",
        describe: Callable[[int], str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._step = max(1, step)
        self._min = minimum
        self._describe = describe

        self._title = QLabel(title)
        self._title.setObjectName("fieldTitle")
        self._caption = QLabel()
        self._caption.setObjectName("fieldCaption")
        self._caption.setWordWrap(True)  # long captions must not force the column wider

        self._slider = QSlider(Qt.Horizontal)
        self._slider.setRange(minimum, maximum)
        self._slider.setSingleStep(self._step)
        self._slider.setPageStep(self._step * 4)

        self._spin = QSpinBox()
        self._spin.setRange(minimum, maximum)
        self._spin.setSingleStep(self._step)
        self._spin.setSuffix(suffix)
        self._spin.setFixedWidth(92)
        self._spin.setAlignment(Qt.AlignRight)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        grid.addWidget(self._title, 0, 0)
        grid.addWidget(self._spin, 0, 1, 2, 1, Qt.AlignVCenter)
        grid.addWidget(self._slider, 1, 0)
        grid.addWidget(self._caption, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)

        self._slider.valueChanged.connect(self._on_slider)
        self._spin.valueChanged.connect(self._on_spin)
        self._update_caption(self._spin.value())

    # -- public API -------------------------------------------------------
    def value(self) -> int:
        return self._spin.value()

    def setValue(self, value: int) -> None:  # noqa: N802 (Qt naming)
        self._spin.setValue(self._snap(value))

    def setCaption(self, text: str) -> None:  # noqa: N802
        self._caption.setText(text)

    # -- internals --------------------------------------------------------
    def _snap(self, value: int) -> int:
        return self._min + round((value - self._min) / self._step) * self._step

    def _on_slider(self, value: int) -> None:
        snapped = self._snap(value)
        if snapped != value:
            self._slider.blockSignals(True)
            self._slider.setValue(snapped)
            self._slider.blockSignals(False)
        self._spin.setValue(snapped)  # emits _on_spin if changed

    def _on_spin(self, value: int) -> None:
        self._slider.blockSignals(True)
        self._slider.setValue(value)
        self._slider.blockSignals(False)
        self._update_caption(value)
        self.valueChanged.emit(value)

    def _update_caption(self, value: int) -> None:
        if self._describe:
            self._caption.setText(self._describe(value))
