#!/bin/bash
# Ring file in, finished film out. Safe to stop and run again: finished frames are kept.
#   video/film.sh ring.glb out/ draft   [render.py options]     quick look at pace and framing
#   video/film.sh ring.glb out/ final   [render.py options]     1080x1920
# Options, e.g.: --gpu --metal white --stone pink
# STORY=detail picks the shots for ornamented rings; PREPARE names a script that assembles a special file.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; PY="${PYTHON:-python3}"
RING="$1"; OUT="$2"; MODE="${3:-draft}"; shift $(( $# < 3 ? $# : 3 ))
W="$OUT/$MODE"; mkdir -p "$W"
[ -f "$OUT/work/stone.ply" ] || "$PY" "$HERE/${PREPARE:-prepare_ring.py}" "$RING" "$OUT/work" ${PREPARE_ARGS:-}
# In the slow macro and set shots every second frame is rendered and the rest are interpolated: tested against true
# frames, no visible difference. In the turning shots that softens the stone, so the final renders all of them.
if [ "$MODE" = draft ]; then Q="--size 360x640 --samples 16 --noise 0.08"; T=2; else Q="--size 1080x1920 --samples 40"; T=1; fi
# shot:last frame:step:seconds
if [ "$STORY" = detail ]; then     # rings with small stones and ornament
  SHOTS="reveal:113:$T:4.75 orbit:119:$T:5 zoomin:131:$T:5.5 rise:119:$T:5 zoomout:131:$T:5.5 finale:131:$T:5.5"
else
  SHOTS="lying:143:$T:6 macro:119:2:5 set:119:2:5 upright:119:$T:5"
fi
TOTAL=0; CUT=""
for s in $SHOTS; do IFS=: read -r shot last step sec <<< "$s"; TOTAL=$((TOTAL + last/step + 1)); CUT="$CUT $shot:$sec"; done
render_all() {
  for s in $SHOTS; do IFS=: read -r shot last step sec <<< "$s"
    "$PY" "$HERE/render.py" "$OUT/work" "$W/exr" --shot $shot --frames 0-$last --step $step $Q "$@" || return 1
  done
}
mkdir -p "$W/exr"
render_all "$@" > "$W/render.log" 2>&1 &
JOB=$!; trap 'pkill -P $JOB 2>/dev/null; kill $JOB 2>/dev/null; exit 130' INT TERM
"$PY" "$HERE/progress.py" "$W/exr" $TOTAL $JOB
wait $JOB || { echo "The render stopped. Last lines of $W/render.log:"; tail -15 "$W/render.log"; exit 1; }
echo "Adding the glare and assembling the film..."
"$PY" "$HERE/finish.py" "$W/exr" "$W/png"
"$HERE/assemble.sh" "$W/png" "$OUT/film-$MODE.mp4" $CUT
