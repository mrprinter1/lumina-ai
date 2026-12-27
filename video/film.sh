#!/bin/bash
# Ring file in, finished film out. Safe to stop and run again: finished frames are kept.
#   video/film.sh ring.glb out/ draft   [render.py options]     quick look at pace and framing
#   video/film.sh ring.glb out/ final   [render.py options]     1080x1920
# Options, e.g.: --gpu --metal white --stone pink
# STORY=detail, calm, hand (on a finger, then in the palm), worlds, or the name of one place in worlds.py picks other sets of shots; in one place MOVES picks
# the moves ("wake rise", or auto); PREPARE names a script that assembles a special file.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"; PY="${PYTHON:-python3}"
RING="$1"; OUT="$2"; MODE="${3:-draft}"; shift $(( $# < 3 ? $# : 3 ))
case "$STORY" in
  ""|detail|calm|worlds|hand) TAG="${STORY:+$STORY-}$MODE"
    [ -z "$PLACES" ] || TAG="worlds-$(echo $PLACES | tr ' ' '-')-$MODE";;
  moon|silk|marble|sun|obsidian|gala|falls|stream|studio|halo|stage|pearls|petals|sunset|worn|palm)
    # MOVES=auto: a different pair of moves for every ring and place, always the same one for the same ring
    if [ "$MOVES" = auto ]; then
      MOVES="$("$PY" -c 'import sys, zlib; n = zlib.crc32(sys.argv[1].encode()); print(["wide","turn","arc","descend","slide","wake","focus"][n % 7], ["close","rise","band"][n // 7 % 3])' "$(basename "$RING") $STORY")"
      echo "Moves: $MOVES"
    fi
    MOVES="${MOVES:-wide close}"; TAG="$STORY"
    [ "$MOVES" = "wide close" ] || TAG="$STORY-$(echo $MOVES | tr ' ' '-')"
    TAG="$TAG-$MODE";;
  *) echo "Unknown place: $STORY. Choose moon silk marble sun obsidian gala falls stream studio halo stage pearls petals sunset worn or palm."; exit 1;;
esac
# every metal and stone keeps its own frames, or a second film would reuse the first one's
METAL=yellow; STONE=diamond; PREV=""
for o in "$@"; do
  case "$PREV" in --metal) METAL="$o";; --stone) STONE="$o";; esac; PREV="$o"
done
[ "$METAL" = white ] || TAG="$TAG-$METAL"
[ "$STONE" = diamond ] || TAG="$TAG-$STONE"
W="$OUT/$TAG"; mkdir -p "$W"
[ -f "$OUT/work/stone.ply" ] || "$PY" "$HERE/${PREPARE:-prepare_ring.py}" "$RING" "$OUT/work" ${PREPARE_ARGS:-}
# In the slow macro and set shots every second frame is rendered and the rest are interpolated: tested against true
# frames, no visible difference. In the turning shots that softens the stone, so the final renders all of them.
if [ "$MODE" = draft ]; then Q="--size 360x640 --samples 16 --noise 0.08"; T=2; else Q="--size 1080x1920 --samples 40"; T=1; fi
# shot:last frame:step:seconds
if [ "$STORY" = detail ]; then     # rings with small stones and ornament
  SHOTS="reveal:113:$T:4.75 orbit:119:$T:5 zoomin:131:$T:5.5 rise:119:$T:5 zoomout:131:$T:5.5 finale:131:$T:5.5"
elif [ "$STORY" = calm ]; then     # still camera, very slow turns; slow enough that every second frame can be interpolated
  SHOTS="dawn:167:2:7 profile:191:2:8 crown:167:2:7 mirror:191:2:8"; export FADE=1.2
elif [ "$STORY" = hand ]; then     # on her finger, then in her palm
  SHOTS="worn-wake:191:2:8 worn-close:167:2:7 palm-wide:191:2:8 palm-rise:167:2:7"; export FADE=1.2
elif [ "$STORY" = worlds ]; then   # a tour of the places in worlds.py, or of PLACES="falls stream"
  SHOTS=""; export FADE=1.2
  for v in ${PLACES:-moon silk marble sun obsidian gala falls stream studio halo stage pearls petals sunset worn palm}; do SHOTS="$SHOTS $v-wide:191:2:8"; done
elif [ -n "$STORY" ]; then         # one place, e.g. STORY=silk, with any moves, e.g. MOVES="wake rise"
  SHOTS=""; export FADE=1.2
  for v in $MOVES; do
    case $v in
      wide|turn|arc|descend|slide|wake|focus) SHOTS="$SHOTS $STORY-$v:191:2:8";;
      close|rise|band) SHOTS="$SHOTS $STORY-$v:167:2:7";;
      *) echo "Unknown move: $v. Whole ring: wide turn arc descend slide wake focus. Close-up: close rise band."; exit 1;;
    esac
  done
else
  SHOTS="lying:143:$T:6 macro:119:2:5 set:119:2:5 upright:119:$T:5"
fi
case "$STORY" in ""|detail|calm) STARS="";; *) STARS="--glare 0.5 --flash 5";; esac   # stones are smaller in the frame there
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
echo "$OUT/film-$TAG.mp4" > "$OUT/latest.txt"
