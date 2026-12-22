#!/bin/bash
# Copies the recordings to iCloud Drive: one .tar per finished day, plus the timetables and
# the measured gaps. Safe to run again: days already copied are skipped.
# Run it by hand: macOS doesn't let background jobs write to iCloud Drive.
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-$HOME/Library/Mobile Documents/com~apple~CloudDocs/Bus Index backup}"
mkdir -p "$DEST/vehicle_positions"
today=$(date -u +%F); new=0; bad=0
for d in data/vehicle_positions/date=*; do
  day=${d##*=}; out="$DEST/vehicle_positions/$day.tar"
  [[ "$day" < "$today" ]] || continue            # still being written
  [[ -e "$out" || -e "$DEST/vehicle_positions/.$day.tar.icloud" ]] && continue
  tar -cf "$out.part" "$d"
  if [[ $(tar -tf "$out.part" | grep -vc '/$') -eq $(find "$d" -type f | wc -l) ]]; then mv "$out.part" "$out"; new=$((new+1))
  else echo "MISMATCH $day"; rm "$out.part"; bad=$((bad+1)); fi
done
extra=(); for x in gtfs headways panel weather; do [[ -d data/$x ]] && extra+=("data/$x"); done
tar -czf "$DEST/timetables_and_results.tar.gz.part" "${extra[@]}" && mv "$DEST/timetables_and_results.tar.gz.part" "$DEST/timetables_and_results.tar.gz"
echo "copied $new new days, $bad failed; $(ls "$DEST/vehicle_positions" | wc -l | tr -d ' ') days in backup; $(du -sh "$DEST" | cut -f1)"
[[ $bad -eq 0 ]]
