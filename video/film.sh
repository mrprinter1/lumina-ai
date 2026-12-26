#!/bin/bash
# Ring file in, finished film out. Safe to stop and run again: finished frames are kept.
#   video/film.sh ring.glb out/ draft   [render.py options]     quick look at pace and framing
#   video/film.sh ring.glb out/ final   [render.py options]     1080x1920
# Options, e.g.: --gpu --metal white --stone pink
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; PY="${PYTHON:-python3}"
RING="$1"; OUT="$2"; MODE="${3:-draft}"; shift $(( $# < 3 ? $# : 3 ))
W="$OUT/$MODE"; mkdir -p "$W"
[ -f "$OUT/work/stone.ply" ] || "$PY" "$HERE/prepare_ring.py" "$RING" "$OUT/work" ${PREPARE_ARGS:-}
# In the slow macro and set shots every second frame is rendered and the rest are interpolated: tested against true
# frames, no visible difference. In the turning shots that softens the stone, so the final renders all of them.
if [ "$MODE" = draft ]; then Q="--size 360x640 --samples 16 --noise 0.08"; T=2; else Q="--size 1080x1920 --samples 40"; T=1; fi
for s in "lying 143 $T" "macro 119 2" "set 119 2" "upright 119 $T"; do set -- "$@"; read -r shot last step <<< "$s"
  "$PY" "$HERE/render.py" "$OUT/work" "$W/exr" --shot $shot --frames 0-$last --step $step $Q "$@"
done
"$PY" "$HERE/finish.py" "$W/exr" "$W/png"
"$HERE/assemble.sh" "$W/png" "$OUT/film-$MODE.mp4"
