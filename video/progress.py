#!/usr/bin/env python3
"""Progress bar for film.sh: counts finished frames in a folder until the render ends.   progress.py exr/ TOTAL PID"""
import glob
import os
import sys
import time

NAMES = {"lying": "black mirror", "macro": "close-up", "set": "pedestal", "upright": "standing",
         "reveal": "out of the dark", "glide": "along the branch", "rise": "up to the stone", "finale": "finale",
         "zoomin": "zoom in", "zoomout": "zoom out", "orbit": "around the ring",
         "dawn": "first light", "profile": "profile", "crown": "close-up", "mirror": "black mirror"}


def clock(sec):
    m = int(sec / 60 + 0.5)
    return "about %dh %02dm" % (m // 60, m % 60) if m >= 60 else "about %d min" % m if m > 1 else "about a minute"


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


folder, total, pid = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
first, begin, shown = None, time.time(), -1
while True:
    running = alive(pid)
    files = glob.glob(os.path.join(folder, "*.exr"))
    done = min(len(files), total)
    if first is None:
        first = done                                                # frames kept from an earlier run don't count as speed
    made = done - first
    left = "estimating..." if made < 2 else "%s left" % clock((time.time() - begin) / made * (total - done))
    shot = os.path.basename(max(files, key=os.path.getmtime)).split("_")[0] if files else ""
    pct = 100 * done // total
    line = "[%s%s] %3d%%  frame %d/%d  %s  %s" % ("█" * (pct * 30 // 100), "░" * (30 - pct * 30 // 100), pct, done, total,
                                                  NAMES.get(shot, shot.replace("-", " ")), left if done < total else "done")
    if sys.stdout.isatty():
        print("\r\033[K" + line, end="", flush=True)
    elif pct // 10 != shown:                                        # in a log file: one line every 10%
        shown = pct // 10
        print(line, flush=True)
    if not running or done >= total:
        break
    time.sleep(1)
print()
