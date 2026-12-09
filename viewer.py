"""The viewer on its own, without the recorder (for development and the tests). Normal use: Start lolrec.bat, which
runs the recorder and the viewer together in the background.

    py viewer.py        then open http://127.0.0.1:8765
"""
from lolrec.server import main

if __name__ == "__main__":
    main()
