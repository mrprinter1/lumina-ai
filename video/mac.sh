#!/bin/bash
# One command for the Mac: installs what the film needs, checks the GPU and times real frames.
#   bash video/mac.sh                      set up + timing test
#   bash video/mac.sh sample final --metal white      the example film, with the ring modelled in sample_cad_ring.py
#   bash video/mac.sh bf009 draft --metal white       the BF-009.1 ring (finds its STL on the Mac)
#   bash video/mac.sh ring.3dm             + a draft film of your ring
#   bash video/mac.sh ring.3dm final --metal white
#   STORY=moon MOVES="wake rise" bash video/mac.sh ring.3dm final --metal yellow      a place and moves from worlds.py
set -e
cd "$(dirname "$0")/.."
VENV=.venv-video
if [ "$(uname)" = Darwin ]; then
  command -v brew >/dev/null || { echo "Homebrew is missing: https://brew.sh"; exit 1; }
  command -v uv >/dev/null || brew install uv
  command -v ffmpeg >/dev/null || brew install ffmpeg
fi
[ -x $VENV/bin/python ] || uv venv -q --python 3.13 $VENV          # Blender's module needs exactly Python 3.13
uv pip install -q --python $VENV/bin/python -r requirements.txt -r video/requirements.txt
export PYTHON="$PWD/$VENV/bin/python"
OUT=films; mkdir -p $OUT

if [ ! -f $OUT/test/timing.txt ]; then
  echo "Timing two full-quality frames..."
  $PYTHON video/sample_cad_ring.py $OUT/sample.stl
  $PYTHON video/prepare_ring.py $OUT/sample.stl $OUT/test/work >/dev/null
  $PYTHON video/render.py $OUT/test/work $OUT/test/exr --shot macro --frames 60-61 --gpu --metal white ${TEST_ARGS:-} 2>/dev/null \
    | grep -E "^(device|frame)" | tee $OUT/test/timing.txt
  $PYTHON video/finish.py $OUT/test/exr $OUT/test/png >/dev/null
  if [ "$(uname)" = Darwin ]; then open $OUT/test/png/macro_0060.png; fi
else cat $OUT/test/timing.txt; fi
SEC=$(tail -1 $OUT/test/timing.txt | sed 's/.* \([0-9.]*\)s$/\1/')
[ -n "$1" ] || $PYTHON -c "print('A final film (384 frames) will take about %.1f hours on this computer' % (384*$SEC/3600))"

[ -n "$1" ] || exit 0
RING="$1"; MODE="${2:-draft}"; shift $(( $# < 2 ? $# : 2 ))
NAME="$(basename "$RING")"; NAME="${NAME%.*}"
case "$NAME" in
  bf009|BF-009*)                                                    # its own assembly and its own shots
    export PREPARE=set_bf009.py STORY="${STORY:-calm}"
    if [ "$RING" = bf009 ]; then
      RING="$(find ~/Downloads ~/Desktop ~/Documents -maxdepth 3 -iname '*BF-009*.stl' 2>/dev/null | head -1 || true)"
      [ -n "$RING" ] || RING="$( (mdfind 'kMDItemFSName == "*BF-009*"c' 2>/dev/null || true) | grep -i '\.stl$' | head -1 || true)"
    fi
    [ -f "$RING" ] || { echo "Cannot find BF-009.1_STL.stl. Save it in Downloads and run the same command again."; exit 1; }
    echo "Using $RING"; NAME=bf009;;
esac
if [ "$RING" = sample ]; then RING=$OUT/sample.stl; $PYTHON video/sample_cad_ring.py $RING; fi
AWAKE=""; command -v caffeinate >/dev/null && AWAKE="caffeinate -i"
$AWAKE video/film.sh "$RING" "$OUT/$NAME" "$MODE" --gpu "$@"
if [ "$(uname)" = Darwin ]; then open "$(cat "$OUT/$NAME/latest.txt")"; fi
