#!/bin/sh
# Builds the shareable widget zip, wired to your private GitHub repo.
# Usage:  sh make_widget_zip.sh OWNER/REPO
#   then paste the read-only token when asked (it is not echoed or saved in your shell history).
set -e
REPO="$1"
[ -n "$REPO" ] || { echo "usage: sh make_widget_zip.sh OWNER/REPO"; exit 1; }
printf "Paste the read-only GitHub token: "; stty -echo; read TOKEN; stty echo; echo
TOKEN=$(printf %s "$TOKEN" | tr -d '[:space:]')
# a hidden paste is easy to do twice: keep only the first token if it appears twice
case "$TOKEN" in github_pat_*github_pat_*) REST="${TOKEN#github_pat_}"; TOKEN="github_pat_${REST%%github_pat_*}"; echo "(token was pasted twice; using one copy)";; esac
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/../07_uebersicht_widget"
TMP="$(mktemp -d)"
cp -R "$SRC/riyadh-barometer.widget" "$TMP/"
cp "$SRC/INSTALL.txt" "$TMP/"
rm -f "$TMP/riyadh-barometer.widget/.last_fetch"
cat > "$TMP/riyadh-barometer.widget/remote.env" <<ENV
DATA_URL="https://api.github.com/repos/$REPO/contents/data.json"
TOKEN="$TOKEN"
ENV
# check the token works before building
if curl -fsS --max-time 10 -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw+json" \
     "https://api.github.com/repos/$REPO/contents/data.json" | grep -q '"signals"'; then
  echo "Token OK: data.json is readable."
else
  echo "WARNING: could not read data.json from $REPO with this token. Check the repo name and token permissions."
fi
OUT="$HERE/../07_riyadh_barometer_widget_live.zip"
rm -f "$OUT"; (cd "$TMP" && zip -qr "$OUT" riyadh-barometer.widget INSTALL.txt -x '*.DS_Store')
# also wire up your own installed copy
LOCAL="$HOME/Library/Application Support/Übersicht/widgets/riyadh-barometer.widget"
[ -d "$LOCAL" ] && cp "$TMP/riyadh-barometer.widget/remote.env" "$LOCAL/" && rm -f "$LOCAL/.last_fetch" && echo "Your installed widget now follows the repo too."
rm -rf "$TMP"
echo "Built: $OUT"
echo "Anyone with this zip can READ data.json (nothing else). Share it only inside the project team."
