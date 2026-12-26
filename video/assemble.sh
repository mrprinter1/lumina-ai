#!/bin/bash
# PNG frames -> 1080x1920 MP4 with slow cross-fades: assemble.sh png/ film.mp4
# A shot rendered with --step 2 is detected and its missing frames are interpolated.
set -e
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
F="scale=1080:1920:flags=lanczos,setsar=1,format=yuv420p"
for s in lying macro set upright; do
  RATE=24; M=""
  [ -f "$1/${s}_0001.png" ] || { RATE=12; M="minterpolate=fps=24:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=none,"; }
  ffmpeg -v error -y -framerate $RATE -pattern_type glob -i "$1/${s}_*.png" -vf "${M}tpad=stop=-1:stop_mode=clone,$F" \
    -t $([ $s = lying ] && echo 6 || echo 5) -r 24 -c:v libx264 -qp 8 -preset fast "$TMP/$s.mp4" &
done; wait
ffmpeg -v error -y -i "$TMP/lying.mp4" -i "$TMP/macro.mp4" -i "$TMP/set.mp4" -i "$TMP/upright.mp4" -filter_complex "\
[0][1]xfade=duration=0.8:offset=5.2[a];[a][2]xfade=duration=0.8:offset=9.4[b];[b][3]xfade=duration=0.8:offset=13.6,\
fade=in:st=0:d=0.8,fade=out:st=17.6:d=1[v]" -map "[v]" -r 24 -c:v libx264 -preset slow -crf 15 -movflags +faststart "$2"
