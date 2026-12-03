#!/usr/bin/env bash
# Copy every image in the local R2 bucket (.wrangler/state) to the remote karshachamling-media bucket.
# Keys, content types and cache headers stay the same, so local `media` rows copied to remote D1
# point at the right files.
#
#   scripts/push_local_media.sh            # upload
#   DRY_RUN=1 scripts/push_local_media.sh  # only list what would be uploaded
#
# Run it from the repo root. Stop `pywrangler dev` first so the local state is fully written.
set -euo pipefail

BUCKET=karshachamling-media
STATE=.wrangler/state/v3/r2
BLOBS="$STATE/$BUCKET/blobs"

# The object index is a SQLite file in WAL mode; read a copy so the live state isn't touched.
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cp "$STATE"/miniflare-R2BucketObject/*.sqlite* "$TMP"/
INDEX=$(grep -l _mf_objects "$TMP"/*.sqlite | head -1)

n=0
while IFS=$'\t' read -r key blob ct cc; do
  n=$((n + 1))
  if [[ -n "${DRY_RUN:-}" ]]; then
    echo "$key  ($ct, $(stat -f %z "$BLOBS/$blob") bytes)"
    continue
  fi
  echo "[$n] $key"
  # </dev/null: stop wrangler from eating the rest of the key list on stdin
  npx wrangler r2 object put "$BUCKET/$key" --file "$BLOBS/$blob" \
    --content-type "$ct" --cache-control "$cc" --remote </dev/null
done < <(sqlite3 -separator $'\t' "$INDEX" \
  "SELECT key, blob_id,
          coalesce(json_extract(http_metadata, '$.contentType'), 'application/octet-stream'),
          coalesce(json_extract(http_metadata, '$.cacheControl'), 'public, max-age=31536000, immutable')
   FROM _mf_objects ORDER BY key")

echo "$n objects"
