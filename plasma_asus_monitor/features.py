"""VCP feature registry and ASUS value labels.

The value maps come from reverse-engineering ASUS DisplayWidgetCenter (see the
docs in ~/Projects/ASUS/DisplayWidgetCenter: VCP_MAPPINGS.md, EASY_FEATURES.md,
DEPENDENCIES.md) and from live probing of an XG27AQDMGR (ROG WOLED).

IMPORTANT ARCHITECTURE NOTE — ASUS vs Dell:
  ASUS monitors *reject the DDC/CI capabilities string* ("Maximum DDC retries
  exceeded") even though individual `getvcp`/`setvcp` work fine. So we CANNOT
  discover features from a capability list like the Dell app did. Instead we
  **probe a known candidate code list** (ASUS_CANDIDATES) with getvcp; a code
  that answers is treated as supported. Enum value-lists are supplied from the
  maps here (the monitor won't advertise them); slider maxima and level counts
  come from the live getvcp reading.

Two things drive the GUI (built into a synthetic ``caps`` dict by
``build_asus_caps`` so the rest of the GUI is unchanged):
  * CONTINUOUS  — codes rendered as a slider (0..max, max read live via getvcp)
  * ENUM_LABELS — codes rendered as a dropdown; labelled from these maps.
"""

from __future__ import annotations

# Human-readable feature names (superset; only supported ones are shown).
FEATURE_NAMES: dict[int, str] = {
    0x10: "Brightness",
    0x12: "Contrast",
    0x14: "Colour Temperature",
    0x16: "Gain — Red",
    0x18: "Gain — Green",
    0x1A: "Gain — Blue",
    0x59: "6-Axis Saturation — Red",
    0x5A: "6-Axis Saturation — Yellow",
    0x5B: "6-Axis Saturation — Green",
    0x5C: "6-Axis Saturation — Cyan",
    0x5D: "6-Axis Saturation — Blue",
    0x5E: "6-Axis Saturation — Magenta",
    0x60: "Input Source",
    0x61: "DisplayPort Stream",
    0x62: "Audio Volume",
    0x6C: "Black Level — Red",
    0x6E: "Black Level — Green",
    0x70: "Black Level — Blue",
    0x72: "Gamma",
    0x87: "VividPixel (Sharpness)",
    0x8A: "Colour Saturation",
    0x8D: "Audio Mute",
    0xCC: "OSD Language",
    0xD6: "Power Mode",
    0xDC: "GameVisual Mode",
    0xE0: "TraceFree (Overdrive)",
    0xE1: "Power Saving",
    0xE3: "Crosshair (GamePlus)",
    0xE4: "GamePlus Timer",
    0xE5: "Shadow Boost",
    0xE6: "Blue Light Filter",
    0x5F: "Adjustable HDR",
    0xE2: "HDR Mode",
    0xEA: "FPS Counter",
    0xEE: "ELMB (Motion Sync)",
    0xF8: "Pixel Cleaning Reminder",
    0xF9: "Screen Move",
}

# Continuous features -> rendered as sliders. Range is 0..max (max via getvcp).
CONTINUOUS: set[int] = {
    0x10, 0x12, 0x16, 0x18, 0x1A,
    0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E,
    0x62, 0x6C, 0x6E, 0x70, 0x87, 0x8A,
}

# --- ASUS enum value maps (discrete dropdowns) ------------------------------
_VCPDC = {  # 0xDC GameVisual mode — CONFIRMED live on XG27AQDMGR (ROG WOLED)
    0x01: "Cinema", 0x02: "Scenery", 0x03: "sRGB Cal", 0x04: "User",
    0x05: "Racing", 0x06: "RTS/RPG", 0x07: "FPS", 0x08: "MOBA",
    0x09: "Night Vision",
}
# 0x0A is a firmware duplicate of sRGB Cal (0x03) — the monitor reports it as the
# active value but the OSD shows the same "sRGB Cal" entry. Map it on read so the
# dropdown highlights sRGB Cal; never offer 0x0A as a separate option.
_VCPDC_READ_ALIAS = {0x0A: 0x03}
_VCP14 = {  # 0x14 Colour Temperature — from DP capability string (values 03-09, 0B)
    0x03: "4000K", 0x04: "5000K", 0x05: "6500K", 0x06: "7500K",
    0x07: "8200K", 0x08: "9300K", 0x09: "10000K", 0x0B: "User",
}
_VCP60 = {  # 0x60 Input source (ASUS codes; sl byte)
    0x0F: "DisplayPort-1", 0x11: "HDMI-1", 0x12: "HDMI-2",
    0x1B: "USB-C-1",
}
_VCP61 = {  # 0x61 DisplayPort Stream (DP version) — VERIFIED live on XG27AQDMGR
    0x01: "DisplayPort 1.2", 0x02: "DisplayPort 1.4",
}
# Input-source values that count as DisplayPort-class (DP + USB-C DP-Alt), where
# the DisplayPort Stream setting is meaningful. On HDMI it's greyed out.
DISPLAYPORT_INPUTS: set[int] = {0x0F, 0x13, 0x1B, 0x1C}
_VCPCC = {  # 0xCC OSD language (ASUS VCPLanguage enum, from RE)
    0x01: "Chinese (Traditional)", 0x02: "English", 0x03: "French",
    0x04: "German", 0x05: "Italian", 0x06: "Japanese", 0x07: "Korean",
    0x08: "Portuguese", 0x09: "Russian", 0x0A: "Spanish", 0x0C: "Turkish",
    0x0D: "Chinese (Simplified)", 0x11: "Croatian", 0x12: "Czech",
    0x14: "Dutch", 0x1A: "Hungarian", 0x1E: "Polish", 0x1F: "Romanian",
    0x23: "Thai", 0x24: "Ukrainian", 0x25: "Vietnamese", 0x26: "Persian",
    0x27: "Indonesian",
}
_VCPD6 = {0x01: "On", 0x04: "Standby / Suspend", 0x05: "Off (write-only)"}
_VCPF8 = {  # 0xF8 Pixel Cleaning Reminder — VERIFIED live (value = hours; 8h confirmed)
    0x00: "Off", 0x02: "2 Hours", 0x04: "4 Hours", 0x08: "8 Hours",
}
_VCP72 = {  # 0x72 Gamma — VERIFIED live via toggle-diff (value = (gamma-1.0)*100, SL byte)
    80: "1.8", 100: "2.0", 120: "2.2", 140: "2.4", 160: "2.6",
}
_VCP8D = {  # 0x8D Audio Mute — VERIFIED live (diff-session7): 1=muted, 2=unmuted
    0x01: "On", 0x02: "Off",
}
_VCPF9 = {  # 0xF9 Screen Move (pixel shift) — Middle=2 confirmed live; order inferred
    0x00: "Off", 0x01: "Light", 0x02: "Middle", 0x03: "Strong",
}
_VCPE3 = {  # 0xE3 Crosshair (GamePlus) — VERIFIED live on XG27AQDMGR (OSD-driven).
    # Values 1-6 are invalid (firmware clamps them); valid set is 0 + 7..15.
    0x00: "Off",
    0x07: "Light Blue Dot",
    0x08: "Green Dot",
    0x09: "Small Light Blue Crosshair",
    0x0A: "Small Green Crosshair",
    0x0B: "Big Blue Crosshair",
    0x0C: "Big Green Crosshair",
    0x0D: "Dynamic Dot",
    0x0E: "Dynamic Small Crosshair",
    0x0F: "Dynamic Big Crosshair",
}

_VCPE4 = {  # 0xE4 GamePlus Timer — VERIFIED live on XG27AQDMGR
    0x00: "Off", 0x01: "30 Minutes", 0x02: "40 Minutes",
    0x03: "50 Minutes", 0x04: "60 Minutes", 0x05: "90 Minutes",
}

# Discrete enums whose full value set we offer (monitor won't advertise them).
_DISCRETE_ENUMS: dict[int, dict[int, str]] = {
    0x14: _VCP14, 0x60: _VCP60, 0x61: _VCP61, 0x72: _VCP72, 0x8D: _VCP8D,
    0xCC: _VCPCC, 0xDC: _VCPDC, 0xD6: _VCPD6, 0xE3: _VCPE3, 0xE4: _VCPE4,
    0xF8: _VCPF8, 0xF9: _VCPF9,
}

# --- ASUS "level" features (0..max dropdowns; max read live via getvcp) ------
# These are manufacturer codes that take a small enumerated value. The monitor
# reports the max (mh/ml) on getvcp; we offer 0..max, labelling Off/level-N and
# overriding with specific names where known.
_LEVEL_LABELS: dict[int, dict[int, str]] = {
    0xE5: {0: "Off", 1: "Level 1", 2: "Level 2", 3: "Level 3", 4: "Dynamic Shadow Boost"},
    0xE6: {0: "Off", 1: "Level 1", 2: "Level 2", 3: "Level 3", 4: "Level 4"},
    0xE0: {0: "Off"},   # TraceFree; remaining levels labelled generically
    0xEA: {0: "Off", 1: "Number", 2: "Bar Graph"},   # FPS counter — VERIFIED live
    # NB: 0x5F "HDR Adjustment" removed — confirmed dead on XG27AQDMGR (does nothing).
}
LEVEL_FEATURES: set[int] = set(_LEVEL_LABELS)

# --- ASUS boolean toggles (single dedicated opcode; Off/On) -----------------
_BOOL_LABELS = {0: "Off", 1: "On"}
BOOLEAN_FEATURES: dict[int, dict[int, str]] = {
    0xE1: _BOOL_LABELS,   # Power Saving
    0xEE: _BOOL_LABELS,   # ELMB / Motion Sync
}

# Combined label registry used by the GUI (enum_label / EnumControl).
ENUM_LABELS: dict[int, dict[int, str]] = {}
ENUM_LABELS.update(_DISCRETE_ENUMS)
ENUM_LABELS.update(_LEVEL_LABELS)
ENUM_LABELS.update(BOOLEAN_FEATURES)

# Disruptive writes that get a confirmation prompt before applying.
# 0x61 DisplayPort Stream reboots the monitor when changed (DP link re-negotiation).
CONFIRM_CODES: set[int] = {0x60, 0x61, 0xD6}

# Features only usable on certain Input Source values (0x60). Greyed out otherwise.
# DisplayPort Stream is only meaningful on DisplayPort-class inputs (DP / USB-C).
INPUT_RESTRICTED_CODES: dict[int, set[int]] = {
    0x61: DISPLAYPORT_INPUTS,
}

# Every code we probe on an ASUS panel (superset across the ROG line).
ASUS_CANDIDATES: list[int] = [
    0x10, 0x12, 0x14, 0x16, 0x18, 0x1A,
    0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E, 0x5F,
    0x60, 0x62, 0x6C, 0x6E, 0x70, 0x72, 0x87, 0x8A, 0x8D,
    0x61, 0xCC, 0xD6, 0xDC,
    0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xEA, 0xEE,
    0xF2,         # Aura / Lighting Effects (compound: effect + colour)
    0xF8, 0xF9,   # Pixel Cleaning Reminder / Screen Move (OLED care)
    0xED,   # Neo Proximity Sensor (compound: distance + screen-off)
    0xFD,   # OLED-care toggle bitfield (Screen Dimming / Logo / Outer Dimming)
]

# Preferred display order in the panel; unlisted editable codes are appended.
DISPLAY_ORDER: list[int] = [
    # System tab (Audio Volume kept last)
    0xE1,                                     # System: power saving
    0x60, 0x61,                               # System: input source / DisplayPort stream
    0xCC, 0xD6,                               # System: OSD language / power mode
    0x8D,                                     # System: audio mute
    0x62,                                     # System: audio volume (bottom of tab)
    # Color tab
    0x14,                                     # colour temperature
    0x16, 0x18, 0x1A,                         # RGB gain (User colour-temp)
    0x72,                                     # gamma
    0x8A,                                     # saturation
    0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E,       # 6-axis saturation
    # GameVisual tab
    0x10, 0x12, 0x87,                         # image basics
    0xDC,                                     # GameVisual mode
    0xE5, 0xE6, 0xE0,                         # shadow boost / blue light / overdrive
    0x6C, 0x6E, 0x70,                         # black levels
    0xEE,                                     # ELMB
    # GamePlus tab
    0xE3, 0xE4, 0xEA,                         # crosshair / timer / fps
    # OLED Care tab
    0xF9, 0xF8,                               # screen move / pixel-cleaning reminder
]


# --- discovery: build a synthetic caps dict from live probe readings ---------
def build_asus_caps(readings: dict) -> dict[int, list[int] | None]:
    """Turn ``{code: VcpReading}`` (from backend.probe_readings) into the
    ``{code: [values] | None}`` caps dict the rest of the GUI consumes.

    * continuous  -> None, but only if the panel reports a usable max (>0)
    * discrete    -> the full known value set from the maps here
    * level       -> 0..max (max from the live reading; skipped if max == 0)
    * boolean     -> [0, 1]
    """
    caps: dict[int, list[int] | None] = {}
    for code, r in readings.items():
        if code in CONTINUOUS:
            if r.maximum > 0:
                caps[code] = None
        elif code in _DISCRETE_ENUMS:
            caps[code] = sorted(_DISCRETE_ENUMS[code].keys())
        elif code in LEVEL_FEATURES:
            if r.maximum > 0:
                caps[code] = list(range(0, r.maximum + 1))
        elif code in BOOLEAN_FEATURES:
            caps[code] = [0, 1]
    return caps


# --- per-GameVisual-mode feature compatibility ------------------------------
# Which controls are LOCKED (not adjustable) in each GameVisual mode. Keyed by the
# 0xDC mode value; a code listed here is disabled while that mode is active.
#
# NB: ASUS's generic DisplayModeCapability_Gaming table proved UNRELIABLE for the
# XG27AQDMGR (it wrongly marked black-level offsets and Blue Light Filter as
# locked, and over-locked sRGB Cal). So these sets are determined EMPIRICALLY by
# write-testing each control per mode (write a value, read it back — if it doesn't
# stick, it's locked). Only verified locks are listed. Unlisted modes lock nothing
# pre-emptively; any stray lock is still caught by set-then-verify (shows ⚠).
#
# Verified on XG27AQDMGR: sRGB Cal locks Contrast, RGB gains, and master Saturation
# (a calibrated mode fixes those); everything else there stays adjustable.
MODE_DISABLED_CODES: dict[int, set[int]] = {
    # sRGB Cal — VERIFIED live (+0x14 colour temp); 0x72 gamma per AppConfig (Gamma=False)
    0x03: {0x12, 0x14, 0x16, 0x18, 0x1A, 0x72, 0x8A},
}
# 0x0A aliases sRGB Cal (0x03), so it inherits the same lock set.
MODE_DISABLED_CODES[0x0A] = MODE_DISABLED_CODES[0x03]

# Features that only exist in specific GameVisual mode(s). Setting one from another
# mode would force a hardware mode switch, so we lock it elsewhere instead.
# Blue Light Filter (0xE6) is Racing-only on the XG27AQDMGR — verified live: setting
# it from ANY mode forces GameVisual to Racing. {code: {allowed mode values}}.
MODE_RESTRICTED_CODES: dict[int, set[int]] = {
    0xE6: {0x05},   # Blue Light Filter -> Racing only
}

# Codes whose value changes when the GameVisual mode changes, so they must be
# re-read after a mode switch (RGB gains, black levels, and the image basics).
MODE_DEPENDENT_CODES: set[int] = {
    0x10, 0x12, 0x16, 0x18, 0x1A, 0x87, 0x8A,
    0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E, 0x6C, 0x6E, 0x70, 0xE5, 0xE6,
}

# Codes whose WRITE can change the active GameVisual mode as a side effect, so
# after applying one we must re-read 0xDC (and everything) and refresh the UI.
# 0xDC is the mode itself; 0xE6 Blue Light Filter forces a switch to Racing on the
# XG27AQDMGR (BLF is a Racing-mode feature), so setting it moves the whole mode.
MODE_AFFECTING_CODES: set[int] = {0xDC, 0xE6}


def normalize_read(code: int, value: int) -> int:
    """Fold firmware read-aliases to their canonical value (e.g. GameVisual
    0x0A -> 0x03 sRGB Cal) so the UI highlights the right dropdown item."""
    if code == 0xDC:
        return _VCPDC_READ_ALIAS.get(value, value)
    return value


def disabled_in_mode(mode_value: int) -> set[int]:
    """Codes that are locked while GameVisual ``mode_value`` is active — both the
    per-mode verified locks and any mode-restricted feature not allowed here."""
    norm = normalize_read(0xDC, mode_value)
    locked = set(MODE_DISABLED_CODES.get(norm, set()))
    for code, allowed in MODE_RESTRICTED_CODES.items():
        if norm not in allowed:
            locked.add(code)
    return locked


def disabled_by_input(input_value: int) -> set[int]:
    """Codes locked because the current Input Source (0x60) doesn't allow them
    (e.g. DisplayPort Stream is greyed on HDMI inputs)."""
    locked = set()
    for code, allowed in INPUT_RESTRICTED_CODES.items():
        if input_value not in allowed:
            locked.add(code)
    return locked


def lock_reason(code: int, mode_value: int, input_value: int | None = None,
                colortemp_value: int | None = None) -> str | None:
    """Human explanation for why ``code`` is locked (mode/input/colour-temp), or None."""
    if (code in INPUT_RESTRICTED_CODES and input_value is not None
            and input_value not in INPUT_RESTRICTED_CODES[code]):
        return "only available on a DisplayPort input"
    if code in COLORTEMP_USER_GATED and colortemp_value != COLORTEMP_USER_VALUE:
        # only relevant when the colour-temp control exists (colortemp_value not None)
        if colortemp_value is not None:
            return "only adjustable when Colour Temperature is set to User"
    norm = normalize_read(0xDC, mode_value)
    if code in MODE_RESTRICTED_CODES and norm not in MODE_RESTRICTED_CODES[code]:
        allowed = ", ".join(
            enum_label(0xDC, m) for m in sorted(MODE_RESTRICTED_CODES[code])
        )
        return f"only available in {allowed} mode"
    if code in MODE_DISABLED_CODES.get(norm, set()):
        return f"locked in {enum_label(0xDC, norm)} mode"
    return None


# --- UI grouping: which sub-tab a feature belongs to ------------------------
# The monitor panel is split into sub-tabs so it isn't overwhelming. GamePlus
# holds the gaming-overlay features; everything else defaults to GameVisual.
# Features move here step by step. Order of tabs is fixed in TAB_ORDER.
TAB_ORDER: list[str] = ["System", "Color", "GameVisual", "GamePlus", "OLED Care",
                        "HDR", "Lighting Effects"]

# Color tab: colour-temperature, RGB gains (its User adjustment), gamma, saturation,
# and 6-axis saturation. (Display Color Space/"Gamut" is NOT a DDC opcode — it lives
# in ASUS's Splendid/ICC calibration engine, confirmed via source RE — so it is out
# of scope for DDC control.)
COLOR_CODES: set[int] = {
    0x14,                                     # Colour Temperature
    0x16, 0x18, 0x1A,                         # RGB gain (User colour-temp)
    0x72,                                     # Gamma
    0x8A,                                     # Colour Saturation
    0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E,       # 6-axis saturation
}
# RGB gains are only adjustable when Colour Temperature is set to "User" (0x0B).
COLORTEMP_CODE = 0x14
COLORTEMP_USER_VALUE = 0x0B
COLORTEMP_USER_GATED: set[int] = {0x16, 0x18, 0x1A}

# OLED-care boolean toggles — each is one bit of the 0xFD toggle register
# (read-modify-write). All VERIFIED writable live on the XG27AQDMGR. Rendered in
# the "OLED Care" tab as on/off controls. (label, bit).
OLED_TOGGLE_REGISTER = 0xFD
OLED_TOGGLES: list[tuple[str, int]] = [
    ("Screen Dimming", 0x0008),   # OLED Display Saver
    ("Logo Detection", 0x0020),   # OLED Adjust Logo
    ("Outer Dimming", 0x2000),    # OLED Outer Dimming
]
# Pixel Cleaning is an ACTION, not a toggle: the app's "Apply" button writes
# 0xFD bit 0x10 = 1 (SetOLEDPixelCleaning(1)) to start the ~6-8 min routine.
OLED_PIXEL_CLEANING_BIT = 0x0010

# 0xFD bit toggles that live on the GameVisual tab instead of OLED Care.
# Uniform Brightness = SetOLEDUniformBrightness -> 0xFD bit 0x40 (source-confirmed).
# It's a boolean; note the firmware turns it off when Adjustable HDR is enabled.
GAMEVISUAL_TOGGLES: list[tuple[str, int]] = [
    ("Uniform Brightness", 0x0040),
]

# Factory Reset — standard MCCS 0x04 "Restore Factory Defaults" (write 1 to
# trigger; ASUS enum FactoryReset = 0x04). A destructive action, behind a confirm.
FACTORY_RESET_CODE = 0x04
FACTORY_RESET_VALUE = 0x01

# Neo Proximity Sensor — a COMPOUND 0xED word (VERIFIED live on XG27AQDMGR):
#   low byte  (sl) = presence distance index
#   high byte (sh) = screen-off delay in minutes
# The two are edited as separate dropdowns that share 0xED (each write preserves
# the other byte). Screen Off is greyed when distance = Off. "Tailored" is out of
# scope. Screen Off has no "off" of its own — it just disables with the sensor.
PROXIMITY_REGISTER = 0xED
PROXIMITY_DISTANCE: dict[int, str] = {0: "Off", 1: "120 cm", 2: "90 cm", 3: "60 cm"}
PROXIMITY_SCREEN_OFF: dict[int, str] = {5: "5 Minutes", 10: "10 Minutes", 15: "15 Minutes"}

GAMEPLUS_CODES: set[int] = {
    0xEA,   # FPS Counter (Off / Number / Bar Graph)
    0xE3,   # Crosshair (6 static + 3 dynamic, single 0xE3 value)
    0xE4,   # GamePlus Timer (Off / 30 / 40 / 50 / 60 / 90 minutes)
}

# System tab: connectivity / power / OSD housekeeping. Audio Volume (0x62) is kept
# last within the tab (DISPLAY_ORDER places it after the others).
SYSTEM_CODES: set[int] = {
    0xE1,   # Power Saving
    0x60,   # Input Source
    0x61,   # DisplayPort Stream
    0xCC,   # OSD Language
    0xD6,   # Power Mode
    0x8D,   # Audio Mute
    0x62,   # Audio Volume (bottom)
}

# OLED-care enum codes (dedicated opcodes; the boolean 0xFD-bit toggles are
# handled separately via OLED_TOGGLES).
OLED_CARE_CODES: set[int] = {
    0xF8,   # Pixel Cleaning Reminder
    0xF9,   # Screen Move
}

# --- HDR (0xE2 compound word) -----------------------------------------------
# Reverse-engineered from DisplayWidgetCenter: GameVisualPage.SetAdvanceHDRMode
# passes 0x01<mode> straight to VCPAPI.SetHDRCurve -> SetVCPFeature(0xE2). So the
# 16-bit 0xE2 value splits as:
#   high byte (sh) = Adjustable HDR  (0x01 = on, 0x00 = off)
#   low  byte (sl) = HDR mode        (1..4; 0 = HDR not active)
# 0x0000 therefore means HDR is disabled entirely. This matches the panel's DP
# caps: E2(0000 0100 01 02 03 04).
HDR_CODE = 0xE2
HDR_MODES: dict[int, str] = {
    0x01: "Cinema HDR",
    0x02: "Gaming HDR",
    0x03: "Console HDR",
    0x04: "DisplayHDR 400 True Black",
}
# Adjustable HDR is its OWN opcode 0x5F (HDRAdjustment), VERIFIED live: toggling it
# in the OSD flips 0x5F between 0x01 (On) and 0x00 (Off). (The 0xE2 high byte is a
# constant 0x01 that rides along with every HDR-mode write — it is NOT the toggle.)
ADJUSTABLE_HDR_CODE = 0x5F
ADJUSTABLE_HDR_LABELS: dict[int, str] = {0x00: "Off", 0x01: "On"}
# Dynamic Brightness Boost is BrightnessBoost = ToggleSettings2 bit 0x20 in source,
# but that enum value ALIASES OLEDAdjustLogo (our verified "Logo Detection") — the
# firmware repurposes the bit per panel. Live traces so far haven't isolated a clean
# on/off change (needs Adjustable HDR held constant), so it's intentionally unmapped.


def hdr_enabled(e2_value: int | None) -> bool:
    """HDR is active iff a mode (low byte) is selected; 0x0000 means off."""
    return e2_value is not None and (e2_value & 0xFF) != 0


# --- Aura / Lighting Effects (0xF2 compound word) ---------------------------
# VERIFIED live (diff-session6). 0xF2 value = sh<<8 | sl:
#   low byte  (sl) = mode: 0=Off 1=Aura Sync 2=Rainbow 3=Color Cycle
#                          4=Static 5=Breathing 6=Strobing
#   high byte (sh) = colour (Static/Breathing/Strobing only):
#                          1=Red 2=Green 3=Blue 4=Cyan 5=Magenta 6=Yellow
# "Aura Sync" is just mode value 1 in the same enum; the OSD shows it as a
# separate on/off that locks the manual effect+colour, so we surface it that way.
AURA_CODE = 0xF2
AURA_SYNC_VALUE = 0x01
AURA_OFF_VALUE = 0x00
AURA_EFFECTS: dict[int, str] = {
    0x00: "Off", 0x02: "Rainbow", 0x03: "Color Cycle",
    0x04: "Static", 0x05: "Breathing", 0x06: "Strobing",
}
AURA_COLOURS: dict[int, str] = {
    0x01: "Red", 0x02: "Green", 0x03: "Blue",
    0x04: "Cyan", 0x05: "Magenta", 0x06: "Yellow",
}
# Modes whose colour (high byte) is user-selectable.
AURA_COLOUR_EFFECTS: set[int] = {0x04, 0x05, 0x06}
# synthetic control key for the Aura Sync on/off toggle (not a real VCP code)
AURA_SYNC_KEY = 0x40000


def aura_sync_on(f2_value: int | None) -> bool:
    return f2_value is not None and (f2_value & 0xFF) == AURA_SYNC_VALUE


def aura_effect_display(f2_value: int | None) -> int:
    """The effect (low byte) to SHOW in the Effect dropdown. The Aura Sync value
    (1) isn't a manual effect, so map it to Off so it never appears as a stray
    '0x01 (current)' entry."""
    low = (f2_value or 0) & 0xFF
    return low if low in AURA_EFFECTS else AURA_OFF_VALUE


def aura_word(effect: int, colour: int) -> int:
    """Build the 0xF2 word to WRITE.
    - Off: must be written as 0x0000 (VERIFIED live). The monitor *reads back* 0x0100
      when off (stale colour in the high byte) but REJECTS a write of 0x0100
      (DDCRC_Verify); only full-zero turns the lighting off.
    - Colour effects (Static/Breathing/Strobing): carry the chosen colour in the high
      byte.
    - Other non-colour effects (Rainbow/Color Cycle): high byte 0x01 (a valid value)."""
    if effect == AURA_OFF_VALUE:
        return 0x0000
    if effect in AURA_COLOUR_EFFECTS:
        colour = colour if colour in AURA_COLOURS else 0x01
    else:
        colour = 0x01
    return (colour << 8) | (effect & 0xFF)


def feature_category(code: int) -> str:
    """Which sub-tab this feature belongs in."""
    if code == HDR_CODE:
        return "HDR"
    if code in SYSTEM_CODES:
        return "System"
    if code in COLOR_CODES:
        return "Color"
    if code in GAMEPLUS_CODES:
        return "GamePlus"
    if code in OLED_CARE_CODES:
        return "OLED Care"
    return "GameVisual"


def disabled_by_colortemp(colortemp_value: int | None) -> set[int]:
    """RGB gains are locked unless Colour Temperature == User."""
    if colortemp_value == COLORTEMP_USER_VALUE:
        return set()
    return set(COLORTEMP_USER_GATED)


def feature_name(code: int) -> str:
    return FEATURE_NAMES.get(code, f"VCP 0x{code:02X}")


def feature_kind(code: int, advertised_values: list[int] | None) -> str | None:
    """Return 'continuous', 'enum', or None (not shown)."""
    if code in CONTINUOUS:
        return "continuous"
    if code in ENUM_LABELS and advertised_values:
        return "enum"
    return None


def enum_label(code: int, value: int) -> str:
    value = normalize_read(code, value)
    known = ENUM_LABELS.get(code, {})
    if value in known:
        return known[value]
    # Level features: generic "Level N" fallback for unlabelled steps.
    if code in LEVEL_FEATURES and value > 0:
        return f"Level {value}"
    return f"0x{value:02X}"


def ordered_editable(caps: dict[int, list[int] | None]) -> list[int]:
    """Editable codes present in caps, in preferred display order."""
    editable = [c for c, v in caps.items() if feature_kind(c, v) is not None]
    ordered = [c for c in DISPLAY_ORDER if c in editable]
    ordered += [c for c in editable if c not in ordered]
    return ordered


# --- compatibility shims (ASUS uses a single GameVisual opcode, no merged
# preset and no USB-C-priority two-level code, so these are inert but keep the
# GUI's call sites working without edits) ------------------------------------
PRESET_CODE = -1  # inert sentinel: ASUS GameVisual is a normal 0xDC enum, not merged
USBC_PRIORITY_CODE = -1
USBC_PRIORITY_OPTIONS: list[tuple[int, str]] = []


def has_merged_preset(caps: dict[int, list[int] | None]) -> bool:
    return False


def build_preset_items(caps: dict[int, list[int] | None]) -> list:
    return []


def has_usbc_priority(caps: dict[int, list[int] | None]) -> bool:
    return False
