#!/usr/bin/env bash
set -euo pipefail
python3 scripts/check_music_compat.py
python3 -m pytest -q --tb=short --basetemp="$(mktemp -d)/tests" \
  proxy/tests/test_{album,app_compat,issue141_artist_album_search,local_first,lxmusic,merge,nm_playlists,official_bind,playlist_tracks,public_playlists,qqdaily,recommend,sidebar_order,source_tag,webui_gateway}.py
python3 -m pytest -q --tb=short lxmusic-service/test_client_and_app.py -k qq_daily
python3 -m pytest -q --tb=short webui-service/test_webui.py
node --test webui-service/test_app_js.js
node .github/sync/library.mjs
