#!/usr/bin/env bash
#
# asus-probe.sh — READ-ONLY capability + VCP capture for an ASUS monitor.
# Run it with the monitor connected, then send the resulting .txt back so support
# for the model can be added. It performs NO writes (no setvcp), so it cannot
# change any monitor setting.
#
# TIP: run it over a DisplayPort connection if you can — ASUS panels reject the
# DDC/CI capability string over HDMI but usually return it over DisplayPort, and
# that string is the authoritative feature list.
#
# Usage:
#   ./asus-probe.sh [label] [bus]
#     label : optional tag for the output filename (e.g. dp / hdmi)
#     bus   : optional /dev/i2c-N number to force (otherwise auto-detected)
#
set -uo pipefail

LABEL="${1:-capture}"
FORCE_BUS="${2:-}"

if ! command -v ddcutil >/dev/null; then
  echo "ERROR: ddcutil not found on PATH."; exit 1
fi

# --- auto-detect the ASUS monitor's I2C bus (first display with Mfg id AUS/ASU) ---
if [ -n "$FORCE_BUS" ]; then
  BUS="$FORCE_BUS"
else
  BUS=$(ddcutil detect 2>/dev/null | awk '
    /^Display|^Invalid/ {bus=""}
    /I2C bus:/ {n=$0; sub(/.*i2c-/,"",n); bus=n}
    /Mfg id:.*(AUS|ASU)/ {print bus; exit}')
fi
if [ -z "${BUS:-}" ]; then
  echo "Could not auto-detect an ASUS monitor bus. Run 'ddcutil detect' and pass the"
  echo "bus number as the 2nd arg, e.g.: ./asus-probe.sh capture 6"
  exit 1
fi

OUT="asus-probe-${LABEL}-$(date +%Y%m%d-%H%M%S).txt"
DD=(ddcutil --bus "$BUS")
SLOW=(ddcutil --bus "$BUS" --sleep-multiplier 2)

{
  echo "###################################################################"
  echo "# ASUS probe   label=$LABEL   bus=/dev/i2c-$BUS   $(date)"
  echo "# ddcutil: $(ddcutil --version 2>/dev/null | head -1)"
  echo "###################################################################"

  echo; echo "===== 1. DETECT ====="
  ddcutil detect 2>&1

  echo; echo "===== 2. CAPABILITIES (authoritative on DisplayPort; rejected on HDMI) ====="
  echo "--- 2a. capabilities --terse ---"
  "${DD[@]}" capabilities --terse 2>&1
  echo "--- 2b. capabilities (parsed) ---"
  "${DD[@]}" capabilities 2>&1
  echo "--- 2c. capabilities --sleep-multiplier 2 --maxtries 15,15,15 (retry harder) ---"
  "${SLOW[@]}" --maxtries 15,15,15 capabilities --terse 2>&1

  echo; echo "===== 3. VCP VERSION / IDENTITY ====="
  for c in DF B6 C8 C9; do printf '0x%s : ' "$c"; "${DD[@]}" getvcp "0x$c" 2>&1 | tr '\n' ' '; echo; done

  echo; echo "===== 4. STANDARD IMAGE / AUDIO CODES ====="
  for c in 10 12 14 16 18 1A 59 5A 5B 5C 5D 5E 5F 60 61 62 6C 6E 70 72 87 8A 8D 90 CC D6; do
    printf '0x%s : ' "$c"; "${DD[@]}" --permit-unknown-feature --noverify getvcp "0x$c" 2>&1 | tr '\n' ' ' | sed 's/  */ /g'; echo
  done

  echo; echo "===== 5. FULL MANUFACTURER RANGE 0xE0-0xFF ====="
  for c in E0 E1 E2 E3 E4 E5 E6 E7 E8 E9 EA EB EC ED EE EF \
           F0 F1 F2 F3 F4 F5 F6 F7 F8 F9 FA FB FC FD FE FF; do
    printf '0x%s : ' "$c"; "${DD[@]}" --permit-unknown-feature --noverify getvcp "0x$c" 2>&1 | tr '\n' ' ' | sed 's/  */ /g'; echo
  done

  echo; echo "===== 6. KEY COMPOUND / TOGGLE CODES (decoded reference) ====="
  echo "0xDC GameVisual mode | 0xE2 HDR (low=mode,high=adjustable) | 0xF2 Aura (low=effect,high=colour)"
  echo "0x61 DisplayPort Stream (1=DP1.2 2=DP1.4) | 0xED Neo Proximity (low=distance,high=screen-off)"
  echo "0xF9 Screen Move | 0xFC/0xFD toggle bitfields (OLED-care, VRR, mute, …)"

  echo; echo "### DONE. Send this file back. ###"
} | tee "$OUT"

echo
echo ">>> Saved: $OUT   (bus=/dev/i2c-$BUS, READ-ONLY — no settings changed)"
