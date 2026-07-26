#!/usr/bin/env bash
#
# asus-diff.sh — toggle-diff helper for identifying unknown ASUS ROG VCP opcodes.
#
# Workflow:
#   1. Run once with a baseline label while the OSD is in a known state.
#   2. Change ONE setting using the monitor's OSD buttons.
#   3. Run again with a new label. The script diffs against the previous
#      snapshot and prints exactly which opcode(s) changed -> that's your map.
#   Repeat step 2/3 for each OSD position (e.g. sRGB, DCI-P3, Wide Gamut).
#
# All getvcp calls are READ-ONLY. The script never writes to the monitor;
# the only changes are the ones you make with the OSD buttons.
#
# Usage:
#   ./asus-diff.sh <label>          # snapshot candidate codes, diff vs previous
#   ./asus-diff.sh --guide          # print the full trace checklist (what to toggle)
#   ./asus-diff.sh --full           # one-shot full 0xE0-0xFF + standard code read
#                                    #   (for read-only stats you can't toggle)
#   ./asus-diff.sh --reset          # start a fresh diff session
#   BUS=7 ./asus-diff.sh <label>    # force a specific i2c bus
#
# To onboard a NEW model, run `./asus-diff.sh --guide` and follow it: for each
# feature you set a value in the OSD then run a labelled snapshot; the printed
# diff is the opcode + value for that setting. Send captures/diff-session/ back.
#
set -uo pipefail

# --- --guide : print the full onboarding trace checklist (no monitor needed) --
if [[ "${1:-}" == "--guide" ]]; then
cat <<'GUIDE'
=================  ASUS trace guide  =================
For each feature: set the value in the monitor's OSD, then run the matching
snapshot command. The printed diff shows the opcode + value for that setting.
Change ONLY the one setting between snapshots. Send captures/diff-session/ back.

  ./asus-diff.sh --reset                 # start clean

GameVisual mode (0xDC) — one snapshot per mode:
  ./asus-diff.sh mode-cinema  / mode-racing / mode-fps / mode-srgb / ...

Colour Temperature (0x14):  ct-4000 ct-5000 ct-6500 ct-7500 ct-8200 ct-9300 ct-10000 ct-user
Gamma (0x72):               gamma-1.8 gamma-2.0 gamma-2.2 gamma-2.4 gamma-2.6
Colour Space (if present):  cs-srgb cs-dcip3 cs-widegamut
Shadow Boost:               sb-off sb-1 sb-2 sb-3 sb-dynamic
Crosshair:                  ch-off ch-1 ch-2 ...   (one per style)
GamePlus Timer:             timer-off timer-30 timer-40 timer-50 timer-60 timer-90
FPS Counter:                fps-off fps-number fps-bar

OLED (OLED panels only) — toggle each on then off:
  Screen Dimming:  dim-on / dim-off        Logo Detection:  logo-on / logo-off
  Outer Dimming:   outer-on / outer-off    Uniform Bright:  uniform-on / uniform-off
  Screen Move:     move-off move-light move-middle move-strong
  Pixel Clean Reminder: reminder-off reminder-2h reminder-4h reminder-8h
  Neo Proximity distance: prox-off prox-60 prox-90 prox-120
  Screen Off delay (proximity on): off-5 off-10 off-15

HDR (enable HDR in the OS/OSD FIRST, else 0xE2 reads 0):
  HDR Mode:        hdr-gaming hdr-cinema hdr-console hdr-400tb
  Adjustable HDR:  adjhdr-on / adjhdr-off

Lighting / Aura (0xF2):
  Aura Sync:       sync-on / sync-off
  Effect:          fx-off fx-rainbow fx-cycle fx-static fx-breathing fx-strobing
  Colour (Static): col-red col-green col-blue col-cyan col-magenta col-yellow

System:
  Audio Mute:      mute-on / mute-off       Input Source:  input-<name>
  DisplayPort Stream: dp-1.2 / dp-1.4 (WARNING: reboots the monitor)
  Power Mode: power-on / power-standby       OSD Language: lang-<name>

Read-only values you CAN'T toggle — capture once with:  ./asus-diff.sh --full
=====================================================
GUIDE
exit 0
fi

# --- candidate opcodes to watch during a toggle-diff -----------------------
# Comprehensive set: standard image/colour/audio codes + the whole 0xE0-0xFF
# manufacturer range, so a trace of ANY ASUS feature is captured. (We avoid the
# full 0x00-0xFF scan because unsupported low codes can hang some panels.)
CANDIDATES="\
10 12 14 16 18 1A 59 5A 5B 5C 5D 5E 5F 60 61 62 6C 6E 70 72 87 8A 8D 90 C0 CC D6 \
DC E0 E1 E2 E3 E4 E5 E6 E7 E8 E9 EA EB EC ED EE EF F0 F2 F8 F9 FA FB FC FD"

# --- workspace -------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKDIR="$SCRIPT_DIR/captures/diff-session"
LOG="$WORKDIR/diff-log.txt"

# --- locate the ASUS monitor's i2c bus -------------------------------------
detect_bus() {
    if [[ -n "${BUS:-}" ]]; then
        echo "$BUS"
        return
    fi
    # Parse `ddcutil detect` for the display whose mfg/model looks like ASUS.
    ddcutil detect 2>/dev/null | awk '
        /^Display/            { bus=""; asus=0 }
        /I2C bus:/            { for(i=1;i<=NF;i++) if($i ~ /i2c-[0-9]+/){ split($i,a,"-"); bus=a[2] } }
        /Mfg id:.*(ASU|AUS)/  { asus=1 }
        /Model:.*(XG|PG|VG|PA|PQ)/ { asus=1 }
        bus!="" && asus==1    { print bus; exit }
    '
}

BUS="$(detect_bus)"
if [[ -z "$BUS" ]]; then
    echo "ERROR: could not auto-detect an ASUS monitor bus." >&2
    echo "       Run 'ddcutil detect' and re-run with BUS=<n> ./asus-diff.sh ..." >&2
    exit 1
fi

read_codes() {  # $1 = space-separated hex codes (no 0x) -> normalized snapshot
    local out c line
    for c in $1; do
        line="$(ddcutil --bus="$BUS" --brief --permit-unknown-feature \
                    getvcp "0x$c" 2>/dev/null | grep -i '^VCP' | head -1)"
        if [[ -z "$line" ]]; then
            line="VCP $c <no-response>"
        fi
        out+="$line"$'\n'
    done
    printf '%s' "$out"
}

# --- --full : one-shot full manufacturer-range read ------------------------
if [[ "${1:-}" == "--full" ]]; then
    RANGE="72"
    for h in $(seq 224 255); do RANGE+=" $(printf '%02X' "$h")"; done
    echo "== Full read (bus i2c-$BUS) : 0x72 + 0xE0-0xFF =="
    echo "   Match these against the values shown in the OSD (OLED Time Track,"
    echo "   Pixel Clean Times, Pixel Clean Interval, etc.)."
    echo
    read_codes "$RANGE"
    exit 0
fi

# --- --reset : clear the session ------------------------------------------
if [[ "${1:-}" == "--reset" ]]; then
    rm -rf "$WORKDIR"
    echo "Diff session reset."
    exit 0
fi

# --- normal toggle-diff snapshot ------------------------------------------
LABEL="${1:-}"
if [[ -z "$LABEL" ]]; then
    echo "Usage: $0 <label> | --guide | --full | --reset" >&2
    echo "  run  $0 --guide   for the full onboarding trace checklist" >&2
    echo "  e.g. $0 fx-static      (baseline), then change OSD, then:" >&2
    echo "       $0 fx-breathing   (diff vs previous shows the opcode)" >&2
    exit 1
fi
LABEL="${LABEL//[^A-Za-z0-9._-]/_}"   # sanitize for filename

mkdir -p "$WORKDIR"

# next snapshot index
IDX=$(printf '%03d' "$(( $(ls "$WORKDIR"/snap-*.txt 2>/dev/null | wc -l) + 1 ))")
SNAP="$WORKDIR/snap-$IDX-$LABEL.txt"
PREV="$(ls -1 "$WORKDIR"/snap-*.txt 2>/dev/null | tail -1)"

echo "Reading candidate opcodes on bus i2c-$BUS ..."
read_codes "$CANDIDATES" > "$SNAP"

{
    echo "======================================================================"
    echo "snapshot $IDX  label='$LABEL'  bus=i2c-$BUS"
    echo "----------------------------------------------------------------------"
    cat "$SNAP"
} >> "$LOG"

if [[ -z "$PREV" ]]; then
    echo
    echo "Baseline saved -> $(basename "$SNAP")"
    echo "Now change ONE setting in the OSD, then run:  $0 <next-label>"
    exit 0
fi

echo
echo "Diff vs $(basename "$PREV"):"
echo "----------------------------------------------------------------------"
# Show only the opcode lines that changed (ignore the <no-response> churn if any).
if diff <(sed 's/[[:space:]]*$//' "$PREV") <(sed 's/[[:space:]]*$//' "$SNAP") \
        | grep -E '^[<>]' ; then
    echo "----------------------------------------------------------------------"
    echo "^ '<' = previous ('$(basename "$PREV" .txt | cut -d- -f3-)')"
    echo "  '>' = current  ('$LABEL')"
    echo "The opcode(s) above map to the OSD setting you just changed."
else
    echo "(no change detected — did the OSD setting actually move?)"
fi

{
    echo "--- diff vs $(basename "$PREV") ---"
    diff "$PREV" "$SNAP"
    echo
} >> "$LOG"

echo
echo "Appended to $LOG"
