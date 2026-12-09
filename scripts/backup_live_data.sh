#!/bin/bash
# Owner-run: copy the live Railway volume (/app/data) to a local tarball before a release.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p _archive/live-backups
STAMP="$(date +%Y%m%d-%H%M%S)"
RAW="_archive/live-backups/app-data-$STAMP.raw.txt"
OUT="_archive/live-backups/app-data-$STAMP.tar.gz"
# Markers let us strip any banner text railway ssh prints around the payload.
railway ssh -- 'echo BEGIN_B64; tar czf - -C /app data | base64 -w0; echo; echo END_B64' > "$RAW"
tr -d '\r' < "$RAW" | sed -n '/^BEGIN_B64$/,/^END_B64$/p' | sed '1d;$d' | tr -d '\r\n' | base64 -d > "$OUT"
echo "files: $(tar tzf "$OUT" | wc -l)"
ls -la "$OUT"
