#!/bin/bash
# Ring file in, finished film out. Safe to stop and run again: finished frames are kept.
#   video/film.sh ring.glb out/ [size] [samples] [extra render.py options, e.g. --gpu --metal white --stone pink]
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; PY="${PYTHON:-python3}"
RING="$1"; OUT="$2"; SIZE="${3:-1080x1920}"; SAMPLES="${4:-128}"; shift $(( $# < 4 ? $# : 4 ))
mkdir -p "$OUT"
[ -f "$OUT/work/stone.ply" ] || "$PY" "$HERE/prepare_ring.py" "$RING" "$OUT/work" ${PREPARE_ARGS:-}
for s in "lying 0-71" "macro 0-59" "set 0-47" "upright 0-47"; do
  "$PY" "$HERE/render.py" "$OUT/work" "$OUT/exr" --shot ${s% *} --frames ${s#* } --size "$SIZE" --samples "$SAMPLES" "$@"
done
"$PY" "$HERE/finish.py" "$OUT/exr" "$OUT/png"
"$HERE/assemble.sh" "$OUT/png" "$OUT/film.mp4"
