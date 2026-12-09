"""Run just the recorder (lolrec normally does this itself, see "Start lolrec.bat"). It waits for a League game,
films it and logs the events.

    py recorder.py              normal use
    py recorder.py --no-video   log events only (no video) - handy for testing
    py recorder.py --once       record a single game, then exit
"""
import argparse

from lolrec.watcher import Watcher


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-video", action="store_true", help="log events only, do not record video")
    ap.add_argument("--once", action="store_true", help="record one game, then exit")
    args = ap.parse_args()
    Watcher(record_video=not args.no_video, once=args.once).run()


if __name__ == "__main__":
    main()
