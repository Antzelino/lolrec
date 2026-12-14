"""By hand, not part of run_all (it needs the internet): does Community Dragon really have every game picture lolrec asks
for (lolrec/names.py GAME_PICTURES)? The tests use a stand-in site. Run it after changing that list, or when pictures
stop showing up after a League patch (Riot moves files now and then).

    py tests/check_cdragon.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import requests

from lolrec.config import DEFAULTS
from lolrec.names import GAME_PICTURES

base = DEFAULTS["cdragon_url"].rstrip("/")
bad = []
for name, path in GAME_PICTURES.items():
    r = requests.get(f"{base}/{path}", timeout=20)
    good = r.status_code == 200 and r.content[:4] == b"\x89PNG"
    print(("ok      " if good else "MISSING ") + name + ("" if good else f"  ({r.status_code}) {path}"))
    if not good:
        bad.append(name)
print(f"\n{len(GAME_PICTURES) - len(bad)} of {len(GAME_PICTURES)} pictures found")
sys.exit(1 if bad else 0)
