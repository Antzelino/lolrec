"""Starts lolrec. Double-click "Start lolrec.bat" - see lolrec/launcher.py."""
import sys

from lolrec.launcher import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
