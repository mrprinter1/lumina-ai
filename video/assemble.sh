#!/bin/bash
# PNG frames -> 1080x1920 MP4 with short cross-fades: assemble.sh png/ film.mp4
set -e
IN=""; for s in lying macro set upright; do IN="$IN -framerate 24 -start_number 0 -i $1/${s}_%04d.png"; done
F="scale=1080:1920:flags=lanczos,setsar=1,format=yuv420p"; X=0.35
ffmpeg -v error -y $IN -filter_complex "[0]$F[a];[1]$F[b];[2]$F[c];[3]$F[d];\
[a][b]xfade=duration=$X:offset=2.65[ab];[ab][c]xfade=duration=$X:offset=4.8[abc];[abc][d]xfade=duration=$X:offset=6.45,\
fade=in:st=0:d=0.4,fade=out:st=8.0:d=0.45[v]" -map "[v]" -c:v libx264 -preset slow -crf 15 -movflags +faststart "$2"
