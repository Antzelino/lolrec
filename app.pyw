"""Starts lolrec. Double-click "Start lolrec.bat" (or use the "lolrec" entry in the Start menu) - see lolrec/launcher.py."""
import sys

from lolrec.launcher import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
