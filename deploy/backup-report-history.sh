#!/usr/bin/env bash
# Back up the report version history to S3.
#
# The content directory (/var/lib/uptocure/reports) is a git repository that
# the refresh job commits to before and after each run. This bundles the whole
# repository into one file and uploads it to a versioned, private bucket, so
# each night's upload is kept as a separate S3 version. The server's IAM role
# (uptocure-ec2-history-backup) may only put objects under history/.
#
# Restore:  aws s3 cp s3://<bucket>/history/reports-history.bundle . \
#           && git clone reports-history.bundle reports
set -euo pipefail

REPO="${UPTOCURE_REPORTS_DIR:-/var/lib/uptocure/reports}"
BUCKET="${UPTOCURE_HISTORY_BUCKET:-uptocure-report-history-100770781887}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

git -C "$REPO" bundle create "$TMP/reports-history.bundle" --all 2>/dev/null
git -C "$REPO" bundle verify "$TMP/reports-history.bundle" >/dev/null
aws s3 cp "$TMP/reports-history.bundle" "s3://$BUCKET/history/reports-history.bundle" \
    --only-show-errors --region eu-west-1
echo "Uploaded $(du -h "$TMP/reports-history.bundle" | cut -f1) bundle, $(git -C "$REPO" rev-list --count HEAD) commits, head $(git -C "$REPO" rev-parse --short HEAD)"
