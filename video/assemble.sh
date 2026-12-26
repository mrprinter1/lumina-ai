#!/bin/bash
# PNG frames -> 1080x1920 MP4 with slow cross-fades:   assemble.sh png/ film.mp4 lying:6 macro:5 ...   (shot:seconds)
# A shot rendered with --step 2 is detected and its missing frames are interpolated.
set -e
DIR="$1"; OUT="$2"; shift 2; X="${FADE:-0.8}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
F="scale=1080:1920:flags=lanczos,setsar=1,format=yuv420p"
IN=""; GRAPH=""; LAST=""; AT=0; N=0
for item in "$@"; do s=${item%:*}; sec=${item#*:}
  RATE=24; M=""
  [ -f "$DIR/${s}_0001.png" ] || { RATE=12; M="minterpolate=fps=24:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=none,"; }
  ffmpeg -v error -y -framerate $RATE -pattern_type glob -i "$DIR/${s}_*.png" -vf "${M}tpad=stop=-1:stop_mode=clone,$F" \
    -t $sec -r 24 -c:v libx264 -qp 8 -preset fast "$TMP/$s.mp4" &
  IN="$IN -i $TMP/$s.mp4"
  if [ $N = 0 ]; then LAST="[0]"; AT=$sec
  else
    GRAPH="$GRAPH$LAST[$N]xfade=duration=$X:offset=$(echo "$AT - $X" | bc)[v$N];"; LAST="[v$N]"; AT=$(echo "$AT + $sec - $X" | bc)
  fi
  N=$((N+1))
done; wait
ffmpeg -v error -y $IN -filter_complex "$GRAPH${LAST}fade=in:st=0:d=0.6,fade=out:st=$(echo "$AT - 1" | bc):d=1[v]" \
  -map "[v]" -r 24 -c:v libx264 -preset slow -crf 15 -movflags +faststart "$OUT"
