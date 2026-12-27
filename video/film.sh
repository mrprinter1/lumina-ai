#!/bin/bash
# Ring file in, finished film out. Safe to stop and run again: finished frames are kept.
#   video/film.sh ring.glb out/ draft   [render.py options]     quick look at pace and framing
#   video/film.sh ring.glb out/ final   [render.py options]     1080x1920
# Options, e.g.: --gpu --metal white --stone pink
# STORY=detail, calm, worlds, or the name of one place in worlds.py picks other sets of shots; PREPARE names a script that assembles a special file.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; PY="${PYTHON:-python3}"
RING="$1"; OUT="$2"; MODE="${3:-draft}"; shift $(( $# < 3 ? $# : 3 ))
TAG="${STORY:+$STORY-}$MODE"; W="$OUT/$TAG"; mkdir -p "$W"
[ -f "$OUT/work/stone.ply" ] || "$PY" "$HERE/${PREPARE:-prepare_ring.py}" "$RING" "$OUT/work" ${PREPARE_ARGS:-}
# In the slow macro and set shots every second frame is rendered and the rest are interpolated: tested against true
# frames, no visible difference. In the turning shots that softens the stone, so the final renders all of them.
if [ "$MODE" = draft ]; then Q="--size 360x640 --samples 16 --noise 0.08"; T=2; else Q="--size 1080x1920 --samples 40"; T=1; fi
# shot:last frame:step:seconds
if [ "$STORY" = detail ]; then     # rings with small stones and ornament
  SHOTS="reveal:113:$T:4.75 orbit:119:$T:5 zoomin:131:$T:5.5 rise:119:$T:5 zoomout:131:$T:5.5 finale:131:$T:5.5"
elif [ "$STORY" = calm ]; then     # still camera, very slow turns; slow enough that every second frame can be interpolated
  SHOTS="dawn:167:2:7 profile:191:2:8 crown:167:2:7 mirror:191:2:8"; export FADE=1.2
elif [ "$STORY" = worlds ]; then   # a tour of every place in worlds.py
  SHOTS="moon-wide:191:2:8 silk-wide:191:2:8 marble-wide:191:2:8 sun-wide:191:2:8 obsidian-wide:191:2:8 gala-wide:191:2:8"; export FADE=1.2
elif [ -n "$STORY" ]; then         # one place, e.g. STORY=silk
  SHOTS="$STORY-wide:191:2:8 $STORY-close:167:2:7"; export FADE=1.2
else
  SHOTS="lying:143:$T:6 macro:119:2:5 set:119:2:5 upright:119:$T:5"
fi
case "$STORY" in ""|detail|calm) STARS="";; *) STARS="--glare 0.9 --flash 4";; esac   # stones are smaller in the frame there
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
"$PY" "$HERE/finish.py" "$W/exr" "$W/png" $STARS
"$HERE/assemble.sh" "$W/png" "$OUT/film-$TAG.mp4" $CUT
