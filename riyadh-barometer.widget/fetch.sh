#!/bin/sh
# Prints the barometer data for the widget.
# If remote.env exists (DATA_URL + TOKEN), downloads the latest data.json at most every 10 minutes
# and keeps the last good copy when offline. Without remote.env it just uses the local data.json.
cd "$(dirname "$0")" || exit 0
[ -f remote.env ] && . ./remote.env
if [ -n "$DATA_URL" ] && [ -z "$(find .last_fetch -mmin -10 2>/dev/null)" ]; then
  touch .last_fetch
  if [ -n "$TOKEN" ]; then
    curl -fsS --max-time 8 -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw+json" \
         "$DATA_URL" -o .data.tmp 2>/dev/null
  else
    curl -fsS --max-time 8 "$DATA_URL" -o .data.tmp 2>/dev/null
  fi
  if [ -s .data.tmp ] && grep -q '"signals"' .data.tmp; then mv .data.tmp data.json; else rm -f .data.tmp; fi
fi
cat data.json
