"""Re-run all analyzers on every recorded game (use after you add or change an analyzer)."""
from lolrec.analyzers import ANALYSIS_VERSION, run_all
from lolrec.config import load_config
from lolrec.storage import iter_games, library_path
from lolrec.util import log, write_json_atomic


def main():
    cfg = load_config()
    lib = library_path(cfg)
    n = 0
    for gid, game in list(iter_games(lib)):
        if game.get("status") != "complete":
            continue
        game = {k: v for k, v in game.items() if k != "_mtime"}
        game["markers"] = run_all(game, cfg)
        game["analysisVersion"] = ANALYSIS_VERSION
        write_json_atomic(lib / gid / "game.json", game)
        n += 1
    log(f"Re-analyzed {n} games.")


if __name__ == "__main__":
    main()
