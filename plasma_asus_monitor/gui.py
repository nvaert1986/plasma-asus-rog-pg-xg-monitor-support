"""PyQt6 GUI: one tab per monitor, live controls, set-then-verify feedback."""

from __future__ import annotations

import os
import time

from PyQt6.QtCore import Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__, calibration, features, input_names
from .calibration import Range
from .ddcutil_backend import (
    DDCError,
    Monitor,
    VcpReading,
    detect_monitors,
    get_vcp,
    probe_readings,
    set_vcp,
    set_vcp_bit,
    set_vcp_field,
    set_vcp_field_noverify,
    set_vcp_word_readback,
    set_vcp_word,
)
from .workers import Worker

_SETTLE_SECONDS = 0.2  # give the panel a moment before reading a value back

# Quick-adjust enum features exposed in the tray's per-monitor submenu.
_TRAY_QUICK = (0xDC, 0x60, 0xCC, 0xD6)  # GameVisual / Input / OSD Language / Power


def app_icon() -> QIcon:
    """A Breeze monitor logo (never the display-config or xwayland icons)."""
    for name in ("monitor", "video-display"):
        icon = QIcon.fromTheme(name)
        if not icon.isNull():
            return icon
    # Fallback: load the Breeze SVG directly if the theme lookup came back empty.
    for path in (
        "/usr/share/icons/breeze/devices/22/monitor.svg",
        "/usr/share/icons/breeze-dark/devices/22/monitor.svg",
    ):
        if os.path.exists(path):
            return QIcon(path)
    return QIcon()


def _blocked_pixmap(size: int = 64):
    """A red 'blocked / not supported' icon as a pixmap (with an emoji fallback)."""
    for name in ("dialog-cancel", "dialog-error", "emblem-error"):
        icon = QIcon.fromTheme(name)
        if not icon.isNull():
            return icon.pixmap(size, size)
    return None


def _message_screen(title: str, body: str, blocked: bool = False) -> QWidget:
    """A centered icon + message widget, used for 'no monitors' / 'no Dell' / an
    unsupported-monitor tab."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.addStretch(1)
    pm = _blocked_pixmap(64) if blocked else None
    if pm is not None:
        icon_label = QLabel()
        icon_label.setPixmap(pm)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(icon_label)
    heading = QLabel(f"<h3>{'⛔ ' if blocked and pm is None else ''}{title}</h3>")
    heading.setTextFormat(Qt.TextFormat.RichText)
    heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(heading)
    text = QLabel(body)
    text.setTextFormat(Qt.TextFormat.RichText)
    text.setWordWrap(True)
    text.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(text)
    lay.addStretch(1)
    return w


# --- status indicator -------------------------------------------------------
class StatusDot(QLabel):
    _STYLES = {
        "idle": ("", ""),
        "busy": ("⟳", "color:#888;"),
        "ok": ("✓", "color:#2e7d32; font-weight:bold;"),
        "warn": ("⚠", "color:#ef6c00; font-weight:bold;"),
        "error": ("✗", "color:#c62828; font-weight:bold;"),
    }

    def __init__(self):
        super().__init__()
        self.setFixedWidth(18)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_state("idle")

    def set_state(self, state: str, tip: str = ""):
        text, style = self._STYLES.get(state, ("", ""))
        self.setText(text)
        self.setStyleSheet(style)
        self.setToolTip(tip)


# --- editable controls ------------------------------------------------------
class _BaseControl(QWidget):
    apply_requested = pyqtSignal(int, int)  # (code, value)

    def __init__(self, code: int):
        super().__init__()
        self.code = code
        self.last_good = 0
        self.lenient = False  # accept a quantised/snapped read-back as success
        self.ok_result = True  # verdict of the most recent apply
        self.status = StatusDot()

    def display_value(self) -> str:
        """Current human-readable value, for the status bar."""
        return self._fmt(self.last_good)

    def set_busy(self):
        self.status.set_state("busy", "applying…")

    def set_error(self, msg: str):
        self._set_silent(self.last_good)
        self.status.set_state("error", msg)

    def revert(self):
        self._set_silent(self.last_good)
        self.status.set_state("idle")

    def load(self, reading: VcpReading):
        """Refresh to a freshly-read value without judging it."""
        self._set_silent(reading.value)
        self.last_good = reading.value
        self.status.set_state("idle")

    def apply_readback(self, reading: VcpReading, requested: int):
        previous = self.last_good
        self._set_silent(reading.value)
        self.last_good = reading.value
        if reading.value == requested:
            self.ok_result = True
            self.status.set_state("ok", f"confirmed = {self._fmt(reading.value)}")
        elif self.lenient and reading.value != previous:
            # Monitor accepted the write but snapped to its nearest supported
            # step (common for sharpness). The change took effect — treat as OK.
            self.ok_result = True
            self.status.set_state(
                "ok", f"applied, snapped to {self._fmt(reading.value)}"
            )
        else:
            self.ok_result = False
            self.status.set_state(
                "warn",
                f"requested {self._fmt(requested)}, monitor reports "
                f"{self._fmt(reading.value)}",
            )

    # subclasses implement:
    def _set_silent(self, value: int):  # pragma: no cover - interface
        raise NotImplementedError

    def _fmt(self, value: int) -> str:
        return str(value)


class ContinuousControl(_BaseControl):
    def __init__(self, code: int, reading: VcpReading, rng: "Range | None" = None):
        super().__init__(code)
        self._syncing = False
        self.last_good = reading.value
        self._apply_bounds(reading, rng)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.spin = QSpinBox()
        self._configure_widgets()
        self._set_silent(reading.value)

        # both widgets stay mirrored (and step-snapped) while dragging/typing…
        self.slider.valueChanged.connect(lambda v: self._sync(v))
        self.spin.valueChanged.connect(lambda v: self._sync(v))
        # …but only push to the monitor once the interaction ends.
        self.slider.sliderReleased.connect(self._emit)
        self.spin.editingFinished.connect(self._emit)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        lay.addWidget(self.status)

    def _apply_bounds(self, reading: VcpReading, rng):
        if rng is not None:
            self.minimum, self.maximum, self.step = rng.minimum, rng.maximum, rng.step
            # calibrated: the value we send is always a valid step, so the
            # read-back should match exactly — no leniency needed.
            self.lenient = False
        else:
            self.minimum, self.maximum, self.step = 0, max(reading.maximum, 1), 1
            # uncalibrated: the panel may clamp/quantise, so accept a snap.
            self.lenient = True

    def _configure_widgets(self):
        for w in (self.slider, self.spin):
            w.setRange(self.minimum, self.maximum)
            w.setSingleStep(self.step)
        span = self.maximum - self.minimum
        self.slider.setPageStep(max(self.step, span // 10 or 1))

    def _snap(self, value: int) -> int:
        value = max(self.minimum, min(self.maximum, value))
        if self.step <= 1:
            return value
        k = round((value - self.minimum) / self.step)
        return max(self.minimum, min(self.maximum, self.minimum + k * self.step))

    def _sync(self, value: int):
        if self._syncing:
            return
        self._syncing = True
        snapped = self._snap(value)
        self.slider.setValue(snapped)
        self.spin.setValue(snapped)
        self._syncing = False

    def _set_silent(self, value: int):
        self._syncing = True
        for w in (self.slider, self.spin):
            w.setValue(max(self.minimum, min(self.maximum, value)))
        self._syncing = False

    def _emit(self):
        self.apply_requested.emit(self.code, self._snap(self.spin.value()))

    def display_value(self) -> str:
        return str(self.spin.value())

    def apply_range(self, rng):
        """Re-bound the widgets after a calibration run."""
        current = self.last_good
        self.minimum, self.maximum, self.step = rng.minimum, rng.maximum, rng.step
        self.lenient = False
        self._configure_widgets()
        self._set_silent(current)


class EnumControl(_BaseControl):
    def __init__(self, code: int, values: list[int], current: int,
                 labels: "dict[int, str] | None" = None):
        super().__init__(code)
        self.last_good = current
        self._labels = dict(labels or {})  # value -> custom display name

        self.combo = QComboBox()
        for v in values:
            self.combo.addItem(self._text(v), v)
        self._set_silent(current)
        self.combo.activated.connect(self._on_activated)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.status)

    def _index_of(self, value: int) -> int:
        for i in range(self.combo.count()):
            if self.combo.itemData(i) == value:
                return i
        return -1

    def _text(self, value: int) -> str:
        custom = self._labels.get(value)
        return custom if custom else features.enum_label(self.code, value)

    def _set_silent(self, value: int):
        idx = self._index_of(value)
        if idx < 0:  # monitor reports a value it didn't advertise — show it anyway
            self.combo.addItem(f"{self._text(value)} (current)", value)
            idx = self.combo.count() - 1
        blocked = self.combo.blockSignals(True)
        self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(blocked)

    def set_labels(self, labels: "dict[int, str] | None"):
        """Replace the custom display labels and refresh the visible item text."""
        self._labels = dict(labels or {})
        for i in range(self.combo.count()):
            self.combo.setItemText(i, self._text(self.combo.itemData(i)))

    def _on_activated(self, index: int):
        self.apply_requested.emit(self.code, self.combo.itemData(index))

    def display_value(self) -> str:
        return self.combo.currentText()

    def _fmt(self, value: int) -> str:
        return self._text(value)


class BitToggleControl(_BaseControl):
    """On/off control backed by a single bit of a shared bitfield register (the
    ASUS 0xFD OLED-care register). Applying does a read-modify-write of that one
    bit; verification checks the bit actually flipped (some are firmware-locked)."""

    toggle_requested = pyqtSignal(int, int, bool)  # (register, bit, turn_on)

    def __init__(self, register: int, bit: int, label: str, on: bool):
        super().__init__(0x10000 | bit)  # synthetic, collision-free control key
        self.register = register
        self.bit = bit
        self.label = label
        self.last_good = 1 if on else 0
        self.checkbox = QCheckBox()
        self._set_silent(1 if on else 0)
        self.checkbox.toggled.connect(
            lambda checked: self.toggle_requested.emit(self.register, self.bit, checked)
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.checkbox)
        lay.addStretch(1)
        lay.addWidget(self.status)

    def _set_silent(self, value: int):
        blocked = self.checkbox.blockSignals(True)
        self.checkbox.setChecked(bool(value))
        self.checkbox.blockSignals(blocked)

    def apply_bit_readback(self, actual_on: bool, requested_on: bool):
        self._set_silent(1 if actual_on else 0)
        self.last_good = 1 if actual_on else 0
        if actual_on == requested_on:
            self.ok_result = True
            self.status.set_state("ok", f"confirmed = {self._fmt(self.last_good)}")
        else:
            self.ok_result = False
            self.status.set_state(
                "warn", "the monitor rejected this toggle (firmware-locked)"
            )

    def _fmt(self, value: int) -> str:
        return "On" if value else "Off"


class CompoundFieldControl(_BaseControl):
    """Dropdown bound to one byte (high or low) of a 16-bit compound register
    (the ASUS 0xED proximity word). Applying preserves the other byte."""

    field_requested = pyqtSignal(int, bool, int)  # (register, high_byte, value)

    def __init__(self, register: int, high: bool, labels: dict[int, str], current: int):
        super().__init__(0x20000 | (register << 1) | (1 if high else 0))  # synthetic key
        self.register = register
        self.high = high
        self._labels = labels
        self.combo = QComboBox()
        for val, name in labels.items():
            self.combo.addItem(name, val)
        self._set_silent(current)
        self.last_good = current
        self.combo.activated.connect(
            lambda idx: self.field_requested.emit(
                self.register, self.high, self.combo.itemData(idx)
            )
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.status)

    def _index_of(self, value: int) -> int:
        for i in range(self.combo.count()):
            if self.combo.itemData(i) == value:
                return i
        return -1

    def _set_silent(self, value: int):
        idx = self._index_of(value)
        if idx < 0:
            self.combo.addItem(f"0x{value:02X} (current)", value)
            idx = self.combo.count() - 1
        blocked = self.combo.blockSignals(True)
        self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(blocked)

    def field_value(self) -> int:
        return self.combo.currentData()

    def apply_field_readback(self, actual: int, requested: int):
        self._set_silent(actual)
        self.last_good = actual
        if actual == requested:
            self.ok_result = True
            self.status.set_state("ok", f"confirmed = {self._fmt(actual)}")
        else:
            self.ok_result = False
            self.status.set_state("warn", f"monitor reports {self._fmt(actual)}")

    def _fmt(self, value: int) -> str:
        return self._labels.get(value, f"0x{value:02X}")

    def display_value(self) -> str:
        return self.combo.currentText()


class PresetControl(_BaseControl):
    """Dell-style merged preset: one dropdown that writes 0xDC or 0x14 per item
    and reads its current selection back via the read-only 0xE2 register."""

    def __init__(self, items: list, current_e2: int):
        super().__init__(features.PRESET_CODE)
        self._items = items
        self._pending = None
        self.last_good = current_e2

        self.combo = QComboBox()
        for it in items:
            self.combo.addItem(it.label)
        self._set_silent(current_e2)
        self.combo.activated.connect(self._on_activated)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.status)

    def _index_for_e2(self, e2_value: int) -> int:
        for i, it in enumerate(self._items):
            if it.e2_value == e2_value:
                return i
        return -1

    def _set_silent(self, e2_value: int):
        idx = self._index_for_e2(e2_value)
        blocked = self.combo.blockSignals(True)
        self.combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.combo.blockSignals(blocked)

    def _on_activated(self, index: int):
        self._pending = self._items[index]
        # write the underlying opcode; verification reads that same opcode back
        self.apply_requested.emit(self._pending.write_code, self._pending.write_value)

    def apply_readback(self, reading: VcpReading, requested: int):
        item = self._pending
        if item is not None and reading.value == requested:
            self.ok_result = True
            self.last_good = item.e2_value
            self._set_silent(item.e2_value)
            self.status.set_state("ok", f"confirmed = {item.label}")
        else:
            self.ok_result = False
            self._set_silent(self.last_good)
            self.status.set_state("warn", "preset did not apply")

    def display_value(self) -> str:
        return self.combo.currentText()

    def _fmt(self, value: int) -> str:
        return next((it.label for it in self._items if it.e2_value == value),
                    f"0x{value:02X}")


class UsbcPriorityControl(_BaseControl):
    """USB-C Prioritization / MST bandwidth (Dell two-level 0xEA / sub-code 0xF8).

    Write-only: the value only reads back meaningfully after a write, so the
    dropdown starts non-committal ("— select —") and each choice writes a 16-bit
    word. Applying it re-negotiates the link, so it's confirmed. On MST/hub
    monitors it takes effect only when daisy-chaining is active.
    """

    def __init__(self, options: list):
        super().__init__(features.USBC_PRIORITY_CODE)
        self._options = options  # list of (word, label)
        self.combo = QComboBox()
        self.combo.addItem("— select —", -1)
        for word, label in options:
            self.combo.addItem(label, word)
        self.combo.activated.connect(self._on_activated)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.status)

    def _on_activated(self, index: int):
        word = self.combo.itemData(index)
        if word is not None and word >= 0:
            self.apply_requested.emit(self.code, word)

    def _set_silent(self, value: int):
        pass  # not readable until written — nothing to restore/display

    def revert(self):
        blocked = self.combo.blockSignals(True)
        self.combo.setCurrentIndex(0)
        self.combo.blockSignals(blocked)
        self.status.set_state("idle")

    def display_value(self) -> str:
        return self.combo.currentText()

    def _fmt(self, value: int) -> str:
        return next((label for word, label in self._options if word == value),
                    f"0x{value:04X}")


# --- rename-inputs dialog ---------------------------------------------------
class RenameInputsDialog(QDialog):
    """Edit app-side friendly names for a monitor's input-source values."""

    def __init__(self, monitor, values: list[int], current: dict[int, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Rename input sources")
        self._values = values
        self._edits: dict[int, QLineEdit] = {}

        outer = QVBoxLayout(self)
        outer.addWidget(QLabel(
            f"Custom names for <b>{monitor.model}</b> inputs "
            f"<span style='color:#888'>· {monitor.short_connector}</span><br>"
            "<span style='color:#888'>Shown in this app only — leave blank to use "
            "the default name.</span>"
        ))
        form = QFormLayout()
        for value in values:
            default = features.enum_label(0x60, value)
            edit = QLineEdit(current.get(value, ""))
            edit.setPlaceholderText(default)
            self._edits[value] = edit
            form.addRow(default + ":", edit)
        outer.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def result_names(self) -> dict[int, str]:
        """Non-empty custom names that differ from the default label."""
        out: dict[int, str] = {}
        for value, edit in self._edits.items():
            name = edit.text().strip()
            if name and name != features.enum_label(0x60, value):
                out[value] = name
        return out


# --- one monitor's panel ----------------------------------------------------
class MonitorPanel(QWidget):
    def __init__(self, monitor: Monitor, caps, values, window: "MainWindow"):
        super().__init__()
        self.monitor = monitor
        self.window_ref = window
        self.controls: dict[int, _BaseControl] = {}
        self.calibration = calibration.load(monitor.serial, monitor.model)
        self.input_names = input_names.load(monitor.serial, monitor.model)

        outer = QVBoxLayout(self)

        header = QLabel(
            f"<b>{monitor.model or 'Unknown'}</b> &nbsp; "
            f"<span style='color:#888'>{monitor.connector} · "
            f"bus {monitor.bus}"
            + (f" · S/N {monitor.serial}" if monitor.serial else "")
            + "</span>"
        )
        header.setTextFormat(Qt.TextFormat.RichText)
        outer.addWidget(header)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        outer.addWidget(line)

        # Explains why controls may be greyed out (re-reading, or mode-locked).
        # Hidden when there's nothing to say.
        self.status_banner = QLabel()
        self.status_banner.setWordWrap(True)
        self.status_banner.setTextFormat(Qt.TextFormat.RichText)
        self.status_banner.setVisible(False)
        outer.addWidget(self.status_banner)

        # One QFormLayout per sub-tab (GameVisual / GamePlus), each in a scroll
        # page, so a single monitor's controls aren't overwhelming. Each monitor
        # gets its own MonitorPanel, so multiple monitors keep independent sub-tabs.
        self.forms: dict[str, QFormLayout] = {}
        self.subtabs = QTabWidget()
        for category in features.TAB_ORDER:
            form = QFormLayout()
            form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            self.forms[category] = form
            page = QWidget()
            page_lay = QVBoxLayout(page)
            page_lay.addLayout(form)
            page_lay.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.subtabs.addTab(scroll, category)

        for code in features.ordered_editable(caps):
            reading = values.get(code)
            if reading is None:
                continue
            kind = features.feature_kind(code, caps.get(code))
            if kind == "continuous":
                ctl: _BaseControl = ContinuousControl(code, reading, self.calibration.get(code))
            elif kind == "enum":
                labels = self.input_names if code == 0x60 else None
                current = features.normalize_read(code, reading.value)
                ctl = EnumControl(code, caps[code], current, labels)
            else:
                continue
            ctl.apply_requested.connect(
                lambda code, value, c=ctl: window.apply_setting(self, c, code, value)
            )
            self.controls[code] = ctl
            self.forms[features.feature_category(code)].addRow(
                features.feature_name(code) + ":", ctl
            )

        # Boolean toggles derived from bits of the 0xFD register. Most live on the
        # OLED Care tab; a few (Uniform Brightness) belong on GameVisual.
        fd_reading = values.get(features.OLED_TOGGLE_REGISTER)
        if fd_reading is not None:
            for tab, toggles in (("OLED Care", features.OLED_TOGGLES),
                                 ("GameVisual", features.GAMEVISUAL_TOGGLES)):
                for label, bit in toggles:
                    on = bool(fd_reading.value & bit)
                    ctl = BitToggleControl(features.OLED_TOGGLE_REGISTER, bit, label, on)
                    ctl.toggle_requested.connect(
                        lambda reg, b, on, c=ctl:
                        window.apply_bit_toggle(self, c, reg, b, on)
                    )
                    self.controls[ctl.code] = ctl
                    self.forms[tab].addRow(label + ":", ctl)
            # Pixel Cleaning: an action (runs the ~6-8 min maintenance routine),
            # not a persistent setting — a button with a strong confirm.
            pc_btn = QPushButton("Start Pixel Cleaning…")
            pc_btn.setToolTip(
                "Run the OLED pixel-cleaning maintenance routine now "
                "(screen unusable for several minutes)."
            )
            pc_btn.clicked.connect(lambda: window.start_pixel_cleaning(self))
            self.forms["OLED Care"].addRow("Pixel Cleaning:", pc_btn)

        # Neo Proximity Sensor — compound 0xED word: distance (low byte) +
        # screen-off minutes (high byte), as two dropdowns. Screen Off greys out
        # when distance = Off.
        self.proximity_ctl = None
        self.screen_off_ctl = None
        ed = values.get(features.PROXIMITY_REGISTER)
        if ed is not None:
            reg = features.PROXIMITY_REGISTER
            self.proximity_ctl = CompoundFieldControl(
                reg, False, features.PROXIMITY_DISTANCE, ed.value & 0xFF)
            self.screen_off_ctl = CompoundFieldControl(
                reg, True, features.PROXIMITY_SCREEN_OFF, (ed.value >> 8) & 0xFF)
            for lbl, ctl in (("Neo Proximity Sensor", self.proximity_ctl),
                             ("Screen Off", self.screen_off_ctl)):
                ctl.name = lbl
                ctl.field_requested.connect(
                    lambda register, high, val, c=ctl:
                    window.apply_field(self, c, register, high, val)
                )
                self.controls[ctl.code] = ctl
                self.forms["OLED Care"].addRow(lbl + ":", ctl)

        # HDR tab. HDR Mode = low byte of the 0xE2 compound word (writing it can
        # reboot the panel, so it uses a delayed-verify path). Adjustable HDR is a
        # separate opcode 0x5F (0=off/1=on, VERIFIED live). When HDR isn't active
        # (0xE2 low byte == 0) the whole tab is greyed with an explanatory note.
        self.hdr_mode_ctl = None
        self.hdr_adjustable_ctl = None
        self.hdr_note = None
        self.hdr_e2 = None
        e2 = values.get(features.HDR_CODE)
        if e2 is not None:
            self.hdr_e2 = e2.value
            self.hdr_note = QLabel()
            self.hdr_note.setWordWrap(True)
            self.hdr_note.setTextFormat(Qt.TextFormat.RichText)
            self.hdr_note.setVisible(False)
            self.forms["HDR"].addRow(self.hdr_note)
            self.hdr_mode_ctl = CompoundFieldControl(
                features.HDR_CODE, False, features.HDR_MODES, e2.value & 0xFF)
            self.hdr_mode_ctl.name = "HDR Mode"
            self.hdr_mode_ctl.field_requested.connect(
                lambda register, high, val, c=self.hdr_mode_ctl:
                window.apply_field(self, c, register, high, val)
            )
            self.controls[self.hdr_mode_ctl.code] = self.hdr_mode_ctl
            self.forms["HDR"].addRow("HDR Mode:", self.hdr_mode_ctl)

            # Adjustable HDR — dedicated opcode 0x5F, a simple On/Off enum.
            adj = values.get(features.ADJUSTABLE_HDR_CODE)
            if adj is not None:
                self.hdr_adjustable_ctl = EnumControl(
                    features.ADJUSTABLE_HDR_CODE, [0, 1], adj.value & 0xFF,
                    features.ADJUSTABLE_HDR_LABELS)
                self.hdr_adjustable_ctl.apply_requested.connect(
                    lambda code, value, c=self.hdr_adjustable_ctl:
                    window.apply_setting(self, c, code, value)
                )
                self.controls[features.ADJUSTABLE_HDR_CODE] = self.hdr_adjustable_ctl
                self.forms["HDR"].addRow("Adjustable HDR:", self.hdr_adjustable_ctl)

            # Dynamic Brightness Boost is intentionally omitted: proven OSD-only on
            # this panel (its vendor bit 0xFD 0x20 is Logo Detection here; toggling
            # Boost in the OSD moved no readable opcode — see diff-session3/4).

        # Lighting Effects tab — 0xF2 compound word (VERIFIED live). Aura Sync is
        # mode value 1; we surface it as an On/Off toggle that locks the manual
        # Effect + Colour. Effect = low byte, Colour = high byte (Static/Breathing/
        # Strobing only).
        self.aura_sync_ctl = None
        self.aura_effect_ctl = None
        self.aura_colour_ctl = None
        self.aura_f2 = None
        f2 = values.get(features.AURA_CODE)
        if f2 is not None:
            self.aura_f2 = f2.value
            self.aura_sync_ctl = EnumControl(
                features.AURA_SYNC_KEY, [0, 1],
                1 if features.aura_sync_on(f2.value) else 0,
                {0: "Off", 1: "On"})
            self.aura_sync_ctl.apply_requested.connect(
                lambda _code, value, c=self.aura_sync_ctl:
                window.apply_aura_sync(self, c, value)
            )
            self.controls[features.AURA_SYNC_KEY] = self.aura_sync_ctl
            self.forms["Lighting Effects"].addRow("Aura Sync:", self.aura_sync_ctl)

            # Effect (low byte). Uses a custom apply that writes the FULL word so
            # non-colour effects (esp. Off) get high byte 0x01 — the only value
            # they were ever confirmed at. Sync's low byte (1) is shown as Off.
            self.aura_effect_ctl = CompoundFieldControl(
                features.AURA_CODE, False, features.AURA_EFFECTS,
                features.aura_effect_display(f2.value))
            self.aura_effect_ctl.name = "Lighting Effect"
            self.aura_effect_ctl.field_requested.connect(
                lambda _register, _high, val, c=self.aura_effect_ctl:
                window.apply_aura_effect(self, c, val)
            )
            self.controls[self.aura_effect_ctl.code] = self.aura_effect_ctl
            self.forms["Lighting Effects"].addRow("Lighting Effect:", self.aura_effect_ctl)

            # Colour (high byte) — only meaningful for Static/Breathing/Strobing.
            self.aura_colour_ctl = CompoundFieldControl(
                features.AURA_CODE, True, features.AURA_COLOURS, (f2.value >> 8) & 0xFF)
            self.aura_colour_ctl.name = "Colour"
            self.aura_colour_ctl.field_requested.connect(
                lambda register, high, val, c=self.aura_colour_ctl:
                window.apply_field(self, c, register, high, val)
            )
            self.controls[self.aura_colour_ctl.code] = self.aura_colour_ctl
            self.forms["Lighting Effects"].addRow("Colour:", self.aura_colour_ctl)

        # placeholder for any sub-tab that ended up empty
        for form in self.forms.values():
            if form.rowCount() == 0:
                form.addRow(QLabel("<i>No settings in this section.</i>"))

        outer.addWidget(self.subtabs, 1)

        buttons = QHBoxLayout()
        refresh = QPushButton("Re-read from monitor")
        refresh.clicked.connect(lambda: window.refresh_panel(self))
        buttons.addWidget(refresh)

        self.calibrate_btn = QPushButton("Calibrate ranges…")
        self.calibrate_btn.setToolTip(
            "Probe each slider's real minimum / maximum / step by briefly writing "
            "test values to the monitor (the screen will flash for a moment). "
            "Result is saved per monitor and reused next time."
        )
        self.calibrate_btn.clicked.connect(lambda: window.calibrate_panel(self))
        has_continuous = any(isinstance(c, ContinuousControl) for c in self.controls.values())
        self.calibrate_btn.setEnabled(has_continuous)
        buttons.addWidget(self.calibrate_btn)

        if 0x60 in self.controls:
            rename_btn = QPushButton("Rename inputs…")
            rename_btn.setToolTip(
                "Give this monitor's inputs friendly names shown in this app "
                "(does not rename them on the monitor itself)."
            )
            rename_btn.clicked.connect(lambda: window.rename_inputs(self))
            buttons.addWidget(rename_btn)

        reset_btn = QPushButton("Factory reset…")
        reset_btn.setToolTip(
            "Restore ALL of this monitor's settings to factory defaults "
            "(cannot be undone)."
        )
        reset_btn.clicked.connect(lambda: window.factory_reset(self))
        buttons.addWidget(reset_btn)

        buttons.addStretch(1)
        outer.addLayout(buttons)

        # Apply the per-GameVisual-mode compatibility gating for the current mode.
        self.apply_mode_gating()

    def current_mode(self) -> int | None:
        """The active GameVisual mode value (0xDC), or None if not present."""
        ctl = self.controls.get(0xDC)
        if isinstance(ctl, EnumControl):
            return ctl.combo.currentData()
        return None

    def current_input(self) -> int | None:
        """The active Input Source value (0x60), or None if not present."""
        ctl = self.controls.get(0x60)
        if isinstance(ctl, EnumControl):
            return ctl.combo.currentData()
        return None

    def current_colortemp(self) -> int | None:
        """The active Colour Temperature value (0x14), or None if not present."""
        ctl = self.controls.get(features.COLORTEMP_CODE)
        if isinstance(ctl, EnumControl):
            return ctl.combo.currentData()
        return None

    def _label_for(self, ctl):
        """The form label paired with a control, across all sub-tab forms."""
        for form in self.forms.values():
            label = form.labelForField(ctl)
            if label is not None:
                return label
        return None

    def _set_banner(self, text: "str | None", kind: str = "info"):
        """Show (or hide, when text is None) the explanatory banner above the
        controls. kind styles it: 'busy' (re-reading) or 'info' (mode lock)."""
        if not text:
            self.status_banner.setVisible(False)
            self.status_banner.clear()
            return
        style = {
            "busy": "background:#fff3cd; color:#8a6d00; border:1px solid #ffe08a;",
            "info": "background:#e7f1ff; color:#1c4e80; border:1px solid #b6d4fe;",
        }.get(kind, "")
        self.status_banner.setStyleSheet(f"{style} border-radius:4px; padding:6px 8px;")
        self.status_banner.setText(text)
        self.status_banner.setVisible(True)

    def apply_mode_gating(self):
        """Enable/disable controls per the current GameVisual mode's compatibility
        set (see features.MODE_DISABLED_CODES). The GameVisual control itself and
        mode-independent controls (input, language, power, volume, GamePlus, …)
        always stay enabled."""
        mode = self.current_mode()
        inp = self.current_input()
        ct = self.current_colortemp()
        disabled = features.disabled_in_mode(mode) if mode is not None else set()
        if inp is not None:
            disabled |= features.disabled_by_input(inp)
        if ct is not None:   # colour-temp control present → gate RGB gains to User
            disabled |= features.disabled_by_colortemp(ct)
        mode_locked, mode_restricted, input_restricted, colortemp_gated = [], [], [], []
        for code, ctl in self.controls.items():
            locked = code in disabled
            ctl.setEnabled(not locked)
            label = self._label_for(ctl)
            if label is not None:
                label.setEnabled(not locked)
            if locked:
                reason = features.lock_reason(code, mode, inp, ct) or "locked in this mode"
                ctl.status.set_state("idle", reason)
                allowed_in = features.INPUT_RESTRICTED_CODES.get(code)
                ct_gated = (code in features.COLORTEMP_USER_GATED
                            and ct is not None and ct != features.COLORTEMP_USER_VALUE
                            and code not in features.disabled_in_mode(mode))
                if allowed_in is not None and (inp is None or inp not in allowed_in):
                    input_restricted.append(code)
                elif ct_gated:
                    colortemp_gated.append(code)
                elif code in features.MODE_RESTRICTED_CODES:
                    mode_restricted.append(code)
                else:
                    mode_locked.append(code)
        parts = []
        if mode_locked:
            names = ", ".join(features.feature_name(c) for c in mode_locked)
            parts.append(
                f"<b>{features.enum_label(0xDC, mode)}</b> mode locks: {names}"
            )
        for code in mode_restricted:
            allowed = ", ".join(
                features.enum_label(0xDC, m)
                for m in sorted(features.MODE_RESTRICTED_CODES[code])
            )
            parts.append(
                f"{features.feature_name(code)} is only available in "
                f"<b>{allowed}</b> mode"
            )
        for code in input_restricted:
            parts.append(
                f"{features.feature_name(code)} is only available on a "
                "<b>DisplayPort</b> input"
            )
        if colortemp_gated:
            names = ", ".join(features.feature_name(c) for c in colortemp_gated)
            parts.append(
                f"{names} adjustable only when Colour Temperature is <b>User</b>"
            )
        self._set_banner("🔒 " + " · ".join(parts) + "." if parts else None, "info")
        self._update_proximity_gating()
        self._update_hdr_gating()
        self._update_aura_gating()

    def _update_aura_gating(self):
        """Aura Sync (0xF2 low byte == 1) locks the manual Effect + Colour. Colour
        is only adjustable for the colour effects (Static / Breathing / Strobing)."""
        if self.aura_effect_ctl is None:
            return
        sync_on = features.aura_sync_on(self.aura_f2)
        effect = self.aura_effect_ctl.field_value()
        # Effect: adjustable unless Aura Sync owns the lighting.
        self.aura_effect_ctl.setEnabled(not sync_on)
        el = self._label_for(self.aura_effect_ctl)
        if el is not None:
            el.setEnabled(not sync_on)
        if sync_on:
            self.aura_effect_ctl.status.set_state("idle", "turn Aura Sync off to set manually")
        # Colour: only when not synced and the effect actually uses a colour.
        colour_ok = (not sync_on) and (effect in features.AURA_COLOUR_EFFECTS)
        self.aura_colour_ctl.setEnabled(colour_ok)
        cl = self._label_for(self.aura_colour_ctl)
        if cl is not None:
            cl.setEnabled(colour_ok)
        if not colour_ok:
            self.aura_colour_ctl.status.set_state(
                "idle",
                "turn Aura Sync off to set manually" if sync_on
                else "only for Static / Breathing / Strobing")

    def _update_hdr_gating(self):
        """Grey the HDR tab and show a note when HDR is not currently active
        (0xE2 low byte == 0). The controls only make sense once HDR is on."""
        if self.hdr_mode_ctl is None:
            return
        active = features.hdr_enabled(self.hdr_e2)
        for ctl in (self.hdr_mode_ctl, self.hdr_adjustable_ctl):
            if ctl is None:
                continue
            ctl.setEnabled(active)
            label = self._label_for(ctl)
            if label is not None:
                label.setEnabled(active)
            if not active:
                ctl.status.set_state("idle", "enable HDR first")
        if active:
            self.hdr_note.setVisible(False)
        else:
            self.hdr_note.setText(
                "⚠ <b>HDR is not enabled.</b> Turn HDR on for this monitor "
                "(Plasma → Display Configuration, or the monitor OSD), then press "
                "<b>Re-read from monitor</b> below — no restart needed."
            )
            self.hdr_note.setStyleSheet(
                "background:#fff3cd; color:#8a6d00; border:1px solid #ffe08a;"
                " border-radius:4px; padding:6px 8px;"
            )
            self.hdr_note.setVisible(True)

    def _update_proximity_gating(self):
        """Screen Off is only adjustable when the proximity sensor is on (distance
        != Off) — grey it out otherwise (shared 0xED word)."""
        p, s = self.proximity_ctl, self.screen_off_ctl
        if p is None or s is None:
            return
        active = p.field_value() != 0
        s.setEnabled(active)
        label = self._label_for(s)
        if label is not None:
            label.setEnabled(active)
        if not active:
            s.status.set_state("idle", "turn the proximity sensor on to set this")

    def set_enabled_controls(self, enabled: bool):
        for ctl in self.controls.values():
            ctl.setEnabled(enabled)
        if enabled:
            has_continuous = any(
                isinstance(c, ContinuousControl) for c in self.controls.values()
            )
            self.calibrate_btn.setEnabled(has_continuous)
        else:
            self.calibrate_btn.setEnabled(False)

    def set_reading(self, reading: bool):
        """Lock the panel while values are re-read from the monitor. While reading
        every control is disabled and shows a busy spinner, so a fast follow-up
        interaction can't fire a write into a half-finished refresh."""
        if reading:
            self._set_banner(
                "⟳ Re-reading from monitor due to updated settings…", "busy"
            )
            for ctl in self.controls.values():
                ctl.setEnabled(False)
                ctl.status.set_state("busy", "re-reading from monitor…")
            self.calibrate_btn.setEnabled(False)
        else:
            # re-enable everything; the caller re-applies per-mode gating next
            # (which sets the mode-lock banner, or clears it)
            self._set_banner(None)
            for ctl in self.controls.values():
                ctl.setEnabled(True)
                ctl.status.set_state("idle")
            has_continuous = any(
                isinstance(c, ContinuousControl) for c in self.controls.values()
            )
            self.calibrate_btn.setEnabled(has_continuous)


# --- main window ------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Plasma ASUS Monitor Support")
        self.setWindowIcon(app_icon())
        self.resize(680, 560)
        self.pool = QThreadPool.globalInstance()
        self.panels: list[MonitorPanel] = []
        self._really_quit = False
        self._tray_hint_shown = False

        self._build_menu_bar()
        self._build_tray()

        self._loading = QWidget()
        lv = QVBoxLayout(self._loading)
        lv.addStretch(1)
        self._loading_label = QLabel("Detecting monitors via ddcutil…")
        self._loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_bar = QProgressBar()
        self._loading_bar.setRange(0, 0)
        self._loading_bar.setFixedWidth(240)
        self._retry_btn = QPushButton("Retry detection")
        self._retry_btn.setVisible(False)
        self._retry_btn.clicked.connect(self._retry_detection)
        lv.addWidget(self._loading_label)
        lv.addWidget(self._loading_bar, alignment=Qt.AlignmentFlag.AlignCenter)
        lv.addWidget(self._retry_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        lv.addStretch(1)
        self.setCentralWidget(self._loading)

        self.statusBar().showMessage("Starting…")
        self.start_detection()

    # -- menu bar ------------------------------------------------------------
    def _build_menu_bar(self):
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        act_min = QAction("Minimize to &Tray", self)
        act_min.setShortcut("Ctrl+M")
        act_min.triggered.connect(self.hide_to_tray)
        file_menu.addAction(act_min)
        file_menu.addSeparator()
        act_exit = QAction("E&xit", self)
        act_exit.setShortcut("Ctrl+Q")
        act_exit.triggered.connect(self.exit_app)
        file_menu.addAction(act_exit)

        help_menu = bar.addMenu("&Help")
        act_about = QAction("&About", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

    def _show_about(self):
        QMessageBox.about(
            self,
            "About Plasma ASUS Monitor Support",
            f"<h3>Plasma ASUS Monitor Support</h3>"
            f"<p>Version {__version__}</p>"
            "<p>Control ASUS monitor settings over DDC/CI on KDE Plasma, "
            "using <code>ddcutil</code> as the backend.</p>"
            "<p>Adjusts brightness, contrast, sharpness, colour preset, input "
            "source, OSD language and power per monitor, with set-then-verify "
            "read-back and optional per-monitor range calibration.</p>"
            "<p style='color:#888'>HDR / VRR / resolution are handled by KDE "
            "Plasma and are intentionally out of scope.</p>",
        )

    # -- system tray ---------------------------------------------------------
    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip("Plasma ASUS Monitor Support")
        self.tray.activated.connect(self._tray_activated)
        self._rebuild_tray_menu()  # minimal until monitors are detected
        self.tray.show()

    def _tray_activated(self, reason):
        # Single left-click -> open the main window. (A Plasma-style in-tray
        # slider popup isn't feasible for a third-party Wayland client — the
        # compositor won't let a normal app anchor a window to the tray icon —
        # so we simply raise the main window instead.)
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_main()

    def show_main(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_to_tray(self):
        if self.tray is not None:
            self.hide()
        else:
            self.showMinimized()

    def _construct_tray_menu(self) -> QMenu:
        menu = QMenu()
        for panel in self.panels:
            sub = menu.addMenu(panel.monitor.tab_label)
            added = False
            for code in _TRAY_QUICK:
                added |= self._add_quick_submenu(sub, panel, code)
            if added:
                sub.addSeparator()
            sub.addAction("Re-read from monitor", lambda _=False, p=panel: self.refresh_panel(p))
            sub.addAction("Calibrate ranges…", lambda _=False, p=panel: self.calibrate_panel(p))
        if self.panels:
            menu.addSeparator()
        menu.addAction("Show / adjust sliders", lambda: self.show_main())
        menu.addAction("Minimize to Tray", self.hide_to_tray)
        menu.addSeparator()
        menu.addAction("Exit application", self.exit_app)
        return menu

    def _rebuild_tray_menu(self):
        if self.tray is None:
            return
        self._tray_menu = self._construct_tray_menu()  # keep a reference alive
        self.tray.setContextMenu(self._tray_menu)

    def _add_quick_submenu(self, parent: QMenu, panel: "MonitorPanel", code: int) -> bool:
        ctl = panel.controls.get(code)
        if ctl is None:
            return False
        sub = parent.addMenu(features.feature_name(code))
        group = QActionGroup(sub)
        group.setExclusive(True)
        if isinstance(ctl, PresetControl):
            for item in ctl._items:
                act = sub.addAction(item.label)
                act.setCheckable(True)
                act.setChecked(item.e2_value == ctl.last_good)
                group.addAction(act)
                act.triggered.connect(
                    lambda _=False, p=panel, c=ctl, it=item: self._tray_apply_preset(p, c, it)
                )
        elif isinstance(ctl, EnumControl):
            for i in range(ctl.combo.count()):
                value = ctl.combo.itemData(i)
                act = sub.addAction(ctl.combo.itemText(i))
                act.setCheckable(True)
                act.setChecked(value == ctl.last_good)
                group.addAction(act)
                act.triggered.connect(
                    lambda _=False, p=panel, c=ctl, v=value: self.apply_setting(p, c, c.code, v)
                )
        else:
            return False
        return True

    def _tray_apply_preset(self, panel, control: "PresetControl", item):
        control._pending = item  # so apply_readback can resolve the selection
        self.apply_setting(panel, control, item.write_code, item.write_value)

    # -- window close / exit -------------------------------------------------
    def closeEvent(self, event):
        if self._really_quit or self.tray is None:
            # No tray to hide into (or a real exit) — quit the app, since
            # quitOnLastWindowClosed is disabled for the minimise-to-tray flow.
            event.accept()
            QApplication.instance().quit()
            return
        event.ignore()
        self.hide()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self.tray.showMessage(
                "Still running",
                "Plasma ASUS Monitor Support is still in the system tray. "
                "Use ‘Exit application’ from its menu to quit.",
                app_icon(),
                4000,
            )

    def exit_app(self):
        reply = QMessageBox.question(
            self,
            "Exit application",
            "Are you sure you want to exit Plasma ASUS Monitor Support?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._really_quit = True
            if self.tray is not None:
                self.tray.hide()
            QApplication.instance().quit()

    # -- detection / snapshot ------------------------------------------------
    def start_detection(self):
        worker = Worker(self._collect_snapshot)
        worker.signals.finished.connect(self._on_detected)
        worker.signals.error.connect(self._on_detect_error)
        self.pool.start(worker)

    def _retry_detection(self):
        """Re-run detection after a failure (e.g. once i2c-dev is loaded), without
        needing to restart the app. Restores the loading screen as the central
        widget in case an error screen replaced it."""
        self.setCentralWidget(self._loading)
        self._retry_btn.setVisible(False)
        self._loading_bar.setVisible(True)
        self._loading_label.setText("Detecting monitors via ddcutil…")
        self.statusBar().showMessage("Re-detecting…")
        self.start_detection()

    @staticmethod
    def _collect_snapshot():
        snapshots = []
        for mon in detect_monitors():
            if not mon.is_asus:
                # Not an ASUS panel — don't probe it; it gets an "unsupported" tab.
                snapshots.append((mon, None, {}))
                continue
            # ASUS panels reject the DDC/CI capabilities string, so we discover
            # features by probing a known candidate code list with getvcp. The
            # probe readings double as the initial values (no second read needed).
            readings = probe_readings(mon.bus, features.ASUS_CANDIDATES)
            caps = features.build_asus_caps(readings)
            values: dict[int, VcpReading] = {
                code: readings[code]
                for code in features.ordered_editable(caps)
                if code in readings
            }
            # keep raw readings that aren't normal caps controls but drive their
            # own tabs: 0xFD (OLED-care toggle bitfield), 0xED (proximity word),
            # 0xE2 (HDR compound word).
            for extra in (features.OLED_TOGGLE_REGISTER, features.PROXIMITY_REGISTER,
                          features.HDR_CODE, features.ADJUSTABLE_HDR_CODE,
                          features.AURA_CODE):
                if extra in readings:
                    values[extra] = readings[extra]
            snapshots.append((mon, caps, values))
        return snapshots

    def _on_detected(self, snapshots):
        if not snapshots:
            self._loading_label.setText(
                "No supported monitors found.\n\n"
                "Only directly-attached DisplayPort / HDMI / USB-C DP-Alt panels "
                "are shown.\nOn a fresh PC this usually means the i2c-dev module "
                "isn't loaded\n(run: sudo modprobe i2c-dev — see the README), or "
                "DDC/CI is off in the OSD."
            )
            self._loading_bar.setVisible(False)
            self._retry_btn.setVisible(True)
            self.statusBar().showMessage("No monitors detected.")
            return

        asus = [s for s in snapshots if s[0].is_asus]
        non_asus = [s for s in snapshots if not s[0].is_asus]

        # No ASUS monitor at all -> blocked screen, nothing to control.
        if not asus:
            vendors = ", ".join(sorted({s[0].vendor for s in non_asus})) or "these"
            self.setCentralWidget(_message_screen(
                "Unsupported monitor(s)",
                "This application only supports <b>ASUS</b> monitors.<br><br>"
                f"Detected: {vendors}. No ASUS monitor was found.",
                blocked=True,
            ))
            self._rebuild_tray_menu()  # will be minimal (no ASUS panels)
            self.statusBar().showMessage("No ASUS monitor found — unsupported.")
            return

        # At least one ASUS: build normal tabs for ASUS, an unsupported tab each
        # for the rest. Only ASUS panels go into self.panels (tray / controls).
        tabs = QTabWidget()
        for mon, caps, values in asus:
            panel = MonitorPanel(mon, caps, values, self)
            self.panels.append(panel)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(panel)
            tabs.addTab(scroll, mon.tab_label)
        for mon, _caps, _values in non_asus:
            tab = _message_screen(
                f"{mon.model or mon.vendor} — not supported",
                f"<b>{mon.vendor}</b> monitor on {mon.short_connector} "
                "is not an ASUS panel.<br><br>"
                "This application only controls ASUS monitors, so it has been "
                "left untouched.",
                blocked=True,
            )
            tabs.addTab(tab, f"{mon.model or mon.vendor} · unsupported")
        self.setCentralWidget(tabs)
        self._rebuild_tray_menu()

        msg = f"{len(asus)} ASUS monitor(s) ready."
        if non_asus:
            msg += f" {len(non_asus)} non-ASUS monitor(s) unsupported."
        self.statusBar().showMessage(msg, 6000)

    def _on_detect_error(self, msg: str):
        self._loading_label.setText(f"Detection failed:\n\n{msg}")
        self._loading_bar.setVisible(False)
        self._retry_btn.setVisible(True)
        self.statusBar().showMessage("Detection failed.")

    # -- applying a setting --------------------------------------------------
    def apply_setting(self, panel: MonitorPanel, control: _BaseControl,
                      code: int, value: int):
        if code in features.CONFIRM_CODES and not self._confirm(code, value):
            control.revert()
            return

        control.set_busy()
        self.statusBar().showMessage(
            f"{panel.monitor.model}: setting {features.feature_name(code)}…"
        )
        bus = panel.monitor.bus
        worker = Worker(self._set_and_verify, bus, code, value)
        worker.signals.finished.connect(
            lambda reading: self._on_applied(panel, control, code, value, reading)
        )
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, control, code, msg)
        )
        self.pool.start(worker)

    @staticmethod
    def _set_and_verify(bus: int, code: int, value: int) -> VcpReading:
        set_vcp(bus, code, value)
        time.sleep(_SETTLE_SECONDS)
        reading = get_vcp(bus, code)  # read straight back from the hardware
        # Fold firmware read-aliases (e.g. GameVisual 0x0A -> 0x03 sRGB Cal) so the
        # write verifies as a match instead of a false mismatch.
        reading.value = features.normalize_read(code, reading.value)
        return reading

    def _on_applied(self, panel, control, code, requested, reading):
        control.apply_readback(reading, requested)
        if isinstance(control, (EnumControl, PresetControl)):
            self._rebuild_tray_menu()  # refresh tray check-marks
        # Some writes change the active GameVisual mode — either the mode control
        # itself (0xDC) or a mode-bound feature like Blue Light Filter (0xE6, which
        # forces Racing). These rewrite many other values and change what's
        # adjustable, so re-read the mode + dependent controls and re-gate.
        if code in features.MODE_AFFECTING_CODES:
            mode_before = panel.current_mode()
            self._refresh_after_mode_change(panel, note_mode_switch=(code != 0xDC),
                                            mode_before=mode_before)
        elif code in (0x60, features.COLORTEMP_CODE):
            # input source changed -> DP Stream gating; colour-temp changed ->
            # RGB-gain (User) gating. Re-apply gating either way.
            panel.apply_mode_gating()
        name = features.feature_name(control.code)
        if control.ok_result:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: {name} = {control.display_value()} ✓", 4000
            )
        else:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: {name} did not take — monitor reports "
                f"{control.display_value()}",
                8000,
            )

    def _refresh_after_mode_change(self, panel, note_mode_switch=False, mode_before=None):
        """After a mode-affecting write, re-read the GameVisual mode (0xDC) itself
        plus the mode-dependent controls off the UI thread, then reload their
        values, refresh the mode dropdown, and re-apply the gating. The panel is
        locked (disabled + 'reading…') during the read so a fast follow-up click
        can't race a half-finished refresh."""
        bus = panel.monitor.bus
        # include 0xDC so a side-effect mode switch (e.g. Blue Light Filter forcing
        # Racing) is reflected in the dropdown, not silently left stale.
        want = [0xDC] + sorted(features.MODE_DEPENDENT_CODES)
        codes = [c for c in want if c in panel.controls]

        panel.set_reading(True)
        self.statusBar().showMessage(
            f"{panel.monitor.model}: re-reading values for the new GameVisual mode…"
        )

        def work():
            out: dict[int, VcpReading] = {}
            for c in codes:
                try:
                    r = get_vcp(bus, c)
                    r.value = features.normalize_read(c, r.value)
                    out[c] = r
                except DDCError:
                    pass
            return out

        worker = Worker(work)
        worker.signals.finished.connect(
            lambda readings: self._apply_mode_refresh(
                panel, readings, note_mode_switch, mode_before
            )
        )
        worker.signals.error.connect(lambda _msg: panel.set_reading(False))
        self.pool.start(worker)

    def _apply_mode_refresh(self, panel, readings, note_mode_switch=False, mode_before=None):
        for c, r in readings.items():
            ctl = panel.controls.get(c)
            if ctl is not None:
                ctl.load(r)   # for 0xDC this updates the GameVisual dropdown
        panel.set_reading(False)         # re-enable panel
        panel.apply_mode_gating()        # then lock whatever this mode disables
        self._rebuild_tray_menu()

        mode_after = panel.current_mode()
        if note_mode_switch and mode_after is not None and mode_after != mode_before:
            # a mode-bound feature (e.g. Blue Light Filter) moved the whole mode
            self.statusBar().showMessage(
                f"{panel.monitor.model}: that setting switched GameVisual to "
                f"{features.enum_label(0xDC, mode_after)}", 6000
            )
        else:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: re-read values for the new GameVisual mode", 4000
            )

    def _on_apply_error(self, panel, control, code, msg):
        control.set_error(msg)
        self.statusBar().showMessage(
            f"{panel.monitor.model}: {features.feature_name(code)} failed — {msg}",
            8000,
        )

    # -- applying an OLED-care bit toggle (0xFD read-modify-write) ------------
    def apply_bit_toggle(self, panel, control, register: int, bit: int, on: bool):
        control.set_busy()
        self.statusBar().showMessage(
            f"{panel.monitor.model}: setting {control.label}…"
        )
        bus = panel.monitor.bus
        worker = Worker(set_vcp_bit, bus, register, bit, on)
        worker.signals.finished.connect(
            lambda newval: self._on_bit_applied(panel, control, bit, on, newval)
        )
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, control, control.code, msg)
        )
        self.pool.start(worker)

    def start_pixel_cleaning(self, panel):
        reply = QMessageBox.question(
            self,
            "Start Pixel Cleaning",
            "Run OLED <b>Pixel Cleaning</b> now?<br><br>"
            "⚠ The screen will <b>not be usable for about 6–8 minutes</b> while "
            "the routine runs. Do not power the monitor off during cleaning.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        bus = panel.monitor.bus
        self.statusBar().showMessage(
            f"{panel.monitor.model}: starting Pixel Cleaning (6–8 min)…"
        )
        worker = Worker(set_vcp_bit, bus, features.OLED_TOGGLE_REGISTER,
                        features.OLED_PIXEL_CLEANING_BIT, True)
        worker.signals.finished.connect(
            lambda _r: self.statusBar().showMessage(
                f"{panel.monitor.model}: Pixel Cleaning started — leave the "
                "monitor on for ~6–8 minutes.", 10000
            )
        )
        worker.signals.error.connect(
            lambda msg: self.statusBar().showMessage(
                f"{panel.monitor.model}: Pixel Cleaning failed — {msg}", 8000
            )
        )
        self.pool.start(worker)

    def factory_reset(self, panel):
        reply = QMessageBox.question(
            self,
            "Factory Reset",
            f"Restore <b>{panel.monitor.model or 'this monitor'}</b> to "
            "<b>factory defaults</b>?<br><br>"
            "⚠ This resets <b>all</b> of the monitor's settings (brightness, colour, "
            "GameVisual, OLED care, HDR, etc.). It <b>cannot be undone</b>.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        bus = panel.monitor.bus
        panel.set_enabled_controls(False)
        self.statusBar().showMessage(f"{panel.monitor.model}: restoring factory defaults…")
        worker = Worker(set_vcp, bus, features.FACTORY_RESET_CODE,
                        features.FACTORY_RESET_VALUE)
        # The monitor re-initialises after a reset; re-read shortly afterwards so
        # every control reflects the restored defaults.
        worker.signals.finished.connect(
            lambda _r: QTimer.singleShot(4000, lambda: self.refresh_panel(panel))
        )
        worker.signals.error.connect(
            lambda msg: (panel.set_enabled_controls(True), self.statusBar().showMessage(
                f"{panel.monitor.model}: factory reset failed — {msg}", 8000))
        )
        self.pool.start(worker)

    def apply_aura_sync(self, panel, control, on):
        """Aura Sync is 0xF2 low byte == 1. Turning it on writes low=1; turning it
        off restores the manual effect shown in the Effect dropdown (Off if that
        isn't a valid manual effect). Colour (high byte) is preserved either way."""
        control.set_busy()
        bus = panel.monitor.bus
        colour = ((panel.aura_f2 or 0) >> 8) & 0xFF
        if on:
            word = (0x01 << 8) | features.AURA_SYNC_VALUE  # 0x0101 (matches trace)
        else:
            eff = (panel.aura_effect_ctl.field_value()
                   if panel.aura_effect_ctl is not None else features.AURA_OFF_VALUE)
            if eff not in features.AURA_EFFECTS:
                eff = features.AURA_OFF_VALUE
            word = features.aura_word(eff, colour)
        self.statusBar().showMessage(f"{panel.monitor.model}: setting Aura Sync…")
        worker = Worker(set_vcp_word_readback, bus, features.AURA_CODE, word)
        worker.signals.finished.connect(
            lambda newval: self._on_aura_sync_applied(panel, control, on, newval)
        )
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, control, features.AURA_CODE, msg)
        )
        self.pool.start(worker)

    def _on_aura_sync_applied(self, panel, control, requested_on, newval):
        panel.aura_f2 = newval
        now_on = features.aura_sync_on(newval)
        control._set_silent(1 if now_on else 0)
        if now_on == requested_on:
            control.ok_result = True
            control.status.set_state("ok", f"confirmed = {'On' if now_on else 'Off'}")
        else:
            control.ok_result = False
            control.status.set_state("warn", f"monitor reports {'On' if now_on else 'Off'}")
        if panel.aura_effect_ctl is not None:
            panel.aura_effect_ctl._set_silent(features.aura_effect_display(newval))
        panel._update_aura_gating()
        self.statusBar().showMessage(
            f"{panel.monitor.model}: Aura Sync = {'On' if now_on else 'Off'} "
            + ("✓" if control.ok_result else "did not take"), 4000
        )

    def apply_aura_effect(self, panel, control, effect):
        """Write the Aura effect as a full 0xF2 word (effect + colour) so non-colour
        effects use high byte 0x01 — otherwise 'Off' from a colour effect writes
        0x<colour>00 which the firmware doesn't treat as off."""
        control.set_busy()
        bus = panel.monitor.bus
        colour = ((panel.aura_f2 or 0) >> 8) & 0xFF
        word = features.aura_word(effect, colour)
        self.statusBar().showMessage(f"{panel.monitor.model}: setting Lighting Effect…")
        worker = Worker(set_vcp_word_readback, bus, features.AURA_CODE, word)
        worker.signals.finished.connect(
            lambda newval: self._on_aura_effect_applied(panel, control, effect, newval)
        )
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, control, features.AURA_CODE, msg)
        )
        self.pool.start(worker)

    def _on_aura_effect_applied(self, panel, control, requested, newval):
        panel.aura_f2 = newval
        actual = newval & 0xFF
        control.apply_field_readback(actual, requested)
        # keep the colour control's shown value in sync with the word we wrote
        if panel.aura_colour_ctl is not None:
            panel.aura_colour_ctl._set_silent((newval >> 8) & 0xFF)
        panel._update_aura_gating()
        name = getattr(control, "name", "setting")
        msg = (f"{name} = {control.display_value()} ✓" if control.ok_result
               else f"{name} did not take")
        self.statusBar().showMessage(f"{panel.monitor.model}: {msg}", 4000)

    def apply_field(self, panel, control, register: int, high: bool, value: int):
        control.set_busy()
        name = getattr(control, "name", "setting")
        bus = panel.monitor.bus
        # Writing the HDR word (0xE2) re-initialises the display (DP renegotiation),
        # so an immediate read-back would run mid-reboot and spuriously fail. Write
        # without verifying, then confirm with a delayed re-read once it's back.
        if register == features.HDR_CODE:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: setting {name} (monitor may flash)…"
            )
            worker = Worker(set_vcp_field_noverify, bus, register, value, high)
            worker.signals.finished.connect(
                lambda word: self._on_hdr_field_sent(panel, control, high, value, word)
            )
            worker.signals.error.connect(
                lambda msg: self._on_apply_error(panel, control, control.code, msg)
            )
            self.pool.start(worker)
            return
        self.statusBar().showMessage(f"{panel.monitor.model}: setting {name}…")
        worker = Worker(set_vcp_field, bus, register, value, high)
        worker.signals.finished.connect(
            lambda newval: self._on_field_applied(panel, control, high, value, newval)
        )
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, control, control.code, msg)
        )
        self.pool.start(worker)

    def _on_hdr_field_sent(self, panel, control, high, requested, word):
        """HDR write went out; the monitor is re-initialising. Show 'applying…'
        and schedule a delayed re-read to confirm (with one retry)."""
        panel.hdr_e2 = word  # optimistic — corrected by the verify read
        control.status.set_state("busy", "applying… (monitor re-initialising)")
        self.statusBar().showMessage(
            f"{panel.monitor.model}: {getattr(control, 'name', 'setting')} sent — "
            "verifying after the monitor re-initialises…"
        )
        QTimer.singleShot(
            5000, lambda: self._verify_hdr(panel, control, high, requested, attempt=1)
        )

    def _verify_hdr(self, panel, control, high, requested, attempt):
        bus = panel.monitor.bus
        worker = Worker(get_vcp, bus, features.HDR_CODE)
        worker.signals.finished.connect(
            lambda r: self._on_hdr_verified(panel, control, high, requested, r.value)
        )
        worker.signals.error.connect(
            lambda _msg: self._hdr_verify_retry(panel, control, high, requested, attempt)
        )
        self.pool.start(worker)

    def _hdr_verify_retry(self, panel, control, high, requested, attempt):
        if attempt < 2:  # monitor still coming back — try once more
            QTimer.singleShot(
                4000,
                lambda: self._verify_hdr(panel, control, high, requested, attempt + 1),
            )
            return
        control.status.set_state(
            "warn", "monitor still re-initialising — press Re-read from monitor"
        )

    def _on_hdr_verified(self, panel, control, high, requested, word):
        panel.hdr_e2 = word
        actual = (word >> 8) & 0xFF if high else word & 0xFF
        control.apply_field_readback(actual, requested)
        # keep the HDR Mode control's shown value in sync with the fresh word
        if panel.hdr_mode_ctl is not None:
            panel.hdr_mode_ctl._set_silent(word & 0xFF)
        panel._update_hdr_gating()
        name = getattr(control, "name", "setting")
        msg = (f"{name} = {control.display_value()} ✓" if control.ok_result
               else f"{name} did not take")
        self.statusBar().showMessage(f"{panel.monitor.model}: {msg}", 4000)

    def _on_field_applied(self, panel, control, high, requested, newval):
        # HDR (0xE2) uses its own delayed-verify path; this handles the 0xED
        # proximity word and the 0xF2 Aura word, which read back immediately.
        actual = (newval >> 8) & 0xFF if high else newval & 0xFF
        control.apply_field_readback(actual, requested)
        if getattr(control, "register", None) == features.AURA_CODE:
            panel.aura_f2 = newval          # effect/colour changed -> re-gate colour
            panel._update_aura_gating()
        else:
            # a distance change may grey/ungrey the Screen Off control
            panel._update_proximity_gating()
        name = getattr(control, "name", "setting")
        if control.ok_result:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: {name} = {control.display_value()} ✓", 4000
            )
        else:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: {name} did not take", 6000
            )

    def _on_bit_applied(self, panel, control, bit, requested_on, newval):
        actual_on = bool(newval & bit)
        control.apply_bit_readback(actual_on, requested_on)
        if control.ok_result:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: {control.label} = "
                f"{control.display_value()} ✓", 4000
            )
        else:
            self.statusBar().showMessage(
                f"{panel.monitor.model}: {control.label} — monitor rejected the change",
                8000,
            )

    def _confirm(self, code: int, value: int) -> bool:
        name = features.feature_name(code)
        label = features.enum_label(code, value)
        if code == 0x60:
            text = (
                f"Switch <b>{name}</b> to <b>{label}</b>?<br><br>"
                "This changes the monitor's active input; the picture may switch "
                "away from this machine."
            )
        elif code == 0x61:
            text = (
                f"Set <b>{name}</b> to <b>{label}</b>?<br><br>"
                "⚠ The monitor will <b>reboot</b> when the DisplayPort version "
                "changes (the link re-negotiates). The screen will go black for "
                "a few seconds."
            )
        else:  # 0xD6 power
            text = (
                f"Set <b>{name}</b> to <b>{label}</b>?<br><br>"
                "This can put the display into standby or turn it off."
            )
        reply = QMessageBox.question(
            self,
            "Confirm change",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    # -- rename inputs (app-side labels) -------------------------------------
    def rename_inputs(self, panel: MonitorPanel):
        ctl = panel.controls.get(0x60)
        if not isinstance(ctl, EnumControl):
            return
        values = [ctl.combo.itemData(i) for i in range(ctl.combo.count())]
        dlg = RenameInputsDialog(panel.monitor, values, panel.input_names, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        names = dlg.result_names()
        input_names.save(panel.monitor.serial, panel.monitor.model, names)
        panel.input_names = names
        ctl.set_labels(names)          # refresh the dropdown text
        self._rebuild_tray_menu()      # and the tray submenu
        self.statusBar().showMessage(f"{panel.monitor.model}: input names updated.", 4000)

    # -- USB-C Prioritization / MST bandwidth (two-level, write-only) --------
    def apply_usbc_priority(self, panel: MonitorPanel, control, word: int):
        label = control._fmt(word)
        reply = QMessageBox.question(
            self,
            "USB-C Prioritization",
            f"Set USB-C Prioritization to <b>{label}</b> on "
            f"<b>{panel.monitor.model}</b>?<br><br>"
            "This re-negotiates the link — the screen may briefly blank and USB "
            "devices may reconnect. On MST/daisy-chain setups it only takes "
            "effect when MST is active.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            control.revert()
            return
        control.set_busy()
        self.statusBar().showMessage(
            f"{panel.monitor.model}: setting USB-C Prioritization…"
        )
        worker = Worker(set_vcp_word, panel.monitor.bus,
                        features.USBC_PRIORITY_CODE, word)
        worker.signals.finished.connect(
            lambda _r: self._on_usbc_applied(panel, control, label)
        )
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, control, features.USBC_PRIORITY_CODE, msg)
        )
        self.pool.start(worker)

    def _on_usbc_applied(self, panel, control, label):
        control.ok_result = True
        control.status.set_state("ok", f"sent: {label} (write-only, not verified)")
        self.statusBar().showMessage(
            f"{panel.monitor.model}: USB-C Prioritization → {label} (sent)", 5000
        )

    # -- manual refresh ------------------------------------------------------
    def refresh_panel(self, panel: MonitorPanel):
        panel.set_enabled_controls(False)
        self.statusBar().showMessage(f"{panel.monitor.model}: re-reading…")
        bus = panel.monitor.bus
        codes = list(panel.controls.keys())
        if panel.hdr_mode_ctl is not None:
            codes.append(features.HDR_CODE)  # real 0xE2 (compound keys are synthetic)
        if panel.aura_effect_ctl is not None:
            codes.append(features.AURA_CODE)  # real 0xF2 (compound/sync keys are synthetic)
        worker = Worker(self._read_values, bus, codes)
        worker.signals.finished.connect(lambda vals: self._on_refreshed(panel, vals))
        worker.signals.error.connect(
            lambda msg: self._on_apply_error(panel, next(iter(panel.controls.values())),
                                             0, msg)
        )
        self.pool.start(worker)

    @staticmethod
    def _read_values(bus: int, codes: list[int]) -> dict[int, VcpReading]:
        out = {}
        for code in codes:
            try:
                out[code] = get_vcp(bus, code)
            except DDCError:
                pass
        return out

    def _on_refreshed(self, panel: MonitorPanel, values: dict[int, VcpReading]):
        for code, reading in values.items():
            if code in panel.controls:
                panel.controls[code].load(reading)
        # HDR (0xE2) is a compound word behind synthetic keys — update it from the
        # raw read so enabling HDR then pressing Re-read ungreys the tab.
        e2 = values.get(features.HDR_CODE)
        if e2 is not None and panel.hdr_mode_ctl is not None:
            panel.hdr_e2 = e2.value
            panel.hdr_mode_ctl._set_silent(e2.value & 0xFF)
            panel.hdr_adjustable_ctl._set_silent((e2.value >> 8) & 0xFF)
        # Aura (0xF2) — likewise a compound word behind synthetic keys.
        f2 = values.get(features.AURA_CODE)
        if f2 is not None and panel.aura_effect_ctl is not None:
            panel.aura_f2 = f2.value
            panel.aura_effect_ctl._set_silent(features.aura_effect_display(f2.value))
            panel.aura_colour_ctl._set_silent((f2.value >> 8) & 0xFF)
            panel.aura_sync_ctl._set_silent(1 if features.aura_sync_on(f2.value) else 0)
        panel.set_enabled_controls(True)
        panel.apply_mode_gating()  # re-apply mode / colour-temp / HDR / proximity gating
        self._rebuild_tray_menu()
        self.statusBar().showMessage(f"{panel.monitor.model}: re-read complete.", 4000)

    # -- calibration ---------------------------------------------------------
    def calibrate_panel(self, panel: MonitorPanel):
        cont = {c: ctl for c, ctl in panel.controls.items()
                if isinstance(ctl, ContinuousControl)}
        if not cont:
            return
        reply = QMessageBox.question(
            self,
            "Calibrate ranges",
            f"Probe the real min/max/step of {len(cont)} slider(s) on "
            f"<b>{panel.monitor.model}</b>?<br><br>"
            "Each control will briefly change to test values, so <b>the screen "
            "will flash</b> for a second or two. Settings are restored afterwards "
            "and the result is saved for next time.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        panel.set_enabled_controls(False)
        panel.calibrate_btn.setEnabled(False)
        self.statusBar().showMessage(f"{panel.monitor.model}: calibrating… (screen may flash)")
        bus = panel.monitor.bus
        maxes = {c: ctl.maximum for c, ctl in cont.items()}
        worker = Worker(self._do_calibrate, bus, maxes)
        worker.signals.finished.connect(lambda ranges: self._on_calibrated(panel, ranges))
        worker.signals.error.connect(lambda msg: self._on_calibrate_error(panel, msg))
        self.pool.start(worker)

    @staticmethod
    def _do_calibrate(bus: int, maxes: dict[int, int]) -> dict[int, Range]:
        return {code: calibration.probe_range(bus, code, mx) for code, mx in maxes.items()}

    def _on_calibrated(self, panel: MonitorPanel, ranges: dict[int, Range]):
        calibration.save(panel.monitor.serial, panel.monitor.model, ranges)
        panel.calibration = ranges
        for code, rng in ranges.items():
            if code in panel.controls:
                panel.controls[code].apply_range(rng)
        panel.set_enabled_controls(True)
        panel.calibrate_btn.setEnabled(True)
        summary = ", ".join(
            f"{features.feature_name(c)} {r.minimum}-{r.maximum}"
            + (f"/{r.step}" if r.step > 1 else "")
            for c, r in ranges.items()
        )
        self.statusBar().showMessage(f"Calibrated: {summary}", 10000)

    def _on_calibrate_error(self, panel: MonitorPanel, msg: str):
        panel.set_enabled_controls(True)
        panel.calibrate_btn.setEnabled(True)
        self.statusBar().showMessage(f"{panel.monitor.model}: calibration failed — {msg}", 8000)
