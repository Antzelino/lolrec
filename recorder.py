"""Run this while you play. It waits for a League game, records it with OBS and logs the events.

    py recorder.py            normal use
    py recorder.py --no-obs   log events only (no video) - handy for testing
    py recorder.py --once     record a single game, then exit
"""
import argparse

from lolrec.watcher import Watcher


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-obs", action="store_true", help="log events only, do not touch OBS")
    ap.add_argument("--once", action="store_true", help="record one game, then exit")
    args = ap.parse_args()
    Watcher(use_obs=not args.no_obs, once=args.once).run()


if __name__ == "__main__":
    main()
