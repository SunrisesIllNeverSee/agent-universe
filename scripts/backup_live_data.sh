#!/bin/bash
# Owner-run: copy the live Railway volume (/app/data) to a local tarball before a release.
# Fails (exit non-zero, no tarball left) unless the stream is complete and the tarball lists cleanly.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p _archive/live-backups
STAMP="$(date +%Y%m%d-%H%M%S)"
RAW="_archive/live-backups/app-data-$STAMP.raw.txt"
OUT="_archive/live-backups/app-data-$STAMP.tar.gz"
ok=0
cleanup() { rm -f "$RAW"; [ "$ok" = 1 ] || rm -f "$OUT"; }
trap cleanup EXIT

# Markers let us strip any banner text railway ssh prints around the payload.
# pipefail runs remotely too, so a failed tar prints no END marker.
railway ssh -- 'set -o pipefail; echo BEGIN_B64; tar czf - -C /app data | base64 | tr -d "\n" && echo && echo END_B64' > "$RAW"

tr -d '\r' < "$RAW" > "$RAW.tmp" && mv "$RAW.tmp" "$RAW"
grep -qx 'BEGIN_B64' "$RAW" || { echo "backup failed: no BEGIN marker" >&2; exit 1; }
grep -qx 'END_B64' "$RAW" || { echo "backup failed: stream incomplete (no END marker)" >&2; exit 1; }
sed -n '/^BEGIN_B64$/,/^END_B64$/p' "$RAW" | sed '1d;$d' | tr -d '\n' | base64 -d > "$OUT"

count="$(tar tzf "$OUT" | wc -l | tr -d ' ')" || { echo "backup failed: tarball does not list" >&2; exit 1; }
[ "$count" -gt 0 ] || { echo "backup failed: empty tarball" >&2; exit 1; }
ok=1
echo "files: $count"
ls -la "$OUT"
