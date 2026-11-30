#!/bin/sh
# Development S3-compatible storage (SeaweedFS, Apache-2.0).
# Writes the S3 identity file from environment/secret files, disables telemetry, then hands off to
# the image entrypoint, which drops privileges to the 'seaweed' user.
set -eu
read_secret() {
  eval "file=\${${1}_FILE:-}"
  if [ -n "$file" ] && [ -f "$file" ]; then cat "$file"; else eval "printf '%s' \"\${$1:-}\""; fi
}
AK="$(read_secret S3_ACCESS_KEY)"
SK="$(read_secret S3_SECRET_KEY)"
[ -n "$AK" ] && [ -n "$SK" ] || { echo "S3 credentials missing" >&2; exit 1; }
umask 077
cat > /tmp/s3.json <<EOF
{"identities":[{"name":"rag","credentials":[{"accessKey":"$AK","secretKey":"$SK"}],
  "actions":["Admin","Read","List","Tagging","Write"]}]}
EOF
chown seaweed:seaweed /tmp/s3.json 2>/dev/null || true
exec /entrypoint.sh server -dir=/data -ip.bind=0.0.0.0 -s3 -s3.port=8333 -s3.config=/tmp/s3.json \
  -master.telemetry=false -master.volumeSizeLimitMB=1024 -volume.max=100
