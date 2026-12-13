"""The fake game library the browser suites look at: made by the recorder's own code in a moment, not filmed in real time.

The game goes through the real Session (events -> timeline markers -> the saved record), driven by a clock that runs as
fast as it is read, and the video is a test picture that is encoded once and kept. So whatever the recorder writes today
is what the viewer is tested against. (Filming a game for real, from the loading screen on, is test_loading.py.)
run_all runs this once, into the folder of slot 99, before the browser suites copy it."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PORT, PROJ, fake_recording, ffmpeg, fresh_project, test_config  # noqa: E402

LEAD = 4.435      # the recording started this long before game second 0 (the loading screen)
LENGTH = 20.97    # of the video


def player(name, champion, team):
    return {"riotIdGameName": name, "summonerName": f"{name}#EUW", "riotId": f"{name}#EUW", "championName": champion,
            "team": team, "isBot": False, "level": 18, "position": "NONE", "scores": {"kills": 5, "deaths": 1, "assists": 1},
            "items": [{"displayName": "Infinity Edge"}], "summonerSpells": {}}


PLAYERS = [player("Tester", "Kai'Sa", "ORDER"), player("Ally1", "Ornn", "ORDER"), player("Ally2", "Lulu", "ORDER")] + \
          [player(f"En{i}", c, "CHAOS") for i, c in zip(range(1, 6), ["Ahri", "Zed", "Lux", "Ashe", "Brand"])]


def event(i, t, name, **more):
    return {"EventID": i, "EventName": name, "EventTime": t, **more}


def kill(i, t, killer, victim, assisters=()):
    return event(i, t, "ChampionKill", KillerName=killer, VictimName=victim, Assisters=list(assisters))


# (the browser suites know these times: change them only together with them)
EVENTS = [
    event(0, 0.1, "GameStart"),
    kill(1, 2.0, "Tester#EUW", "En1"),
    kill(2, 3.0, "Tester", "En2", ["Ally1"]), event(102, 3.0, "Multikill", KillerName="Tester", KillStreak=2),
    kill(3, 4.0, "Tester", "En3"), event(103, 4.0, "Multikill", KillerName="Tester", KillStreak=3),
    kill(4, 5.0, "Tester", "En4"), event(104, 5.0, "Multikill", KillerName="Tester", KillStreak=4),
    kill(5, 6.0, "Tester", "En5"), event(105, 6.0, "Multikill", KillerName="Tester", KillStreak=5),
    kill(6, 8.0, "En2", "Tester"),
    kill(7, 9.0, "Ally1", "En3", ["Tester"]),
    kill(8, 10.0, "En1", "Ally1"),
    kill(9, 11.0, "En1", "Ally2"), event(110, 11.0, "Multikill", KillerName="En1", KillStreak=2),
    kill(10, 12.0, "Turret_T200_L1_A", "Ally2"),
    kill(11, 13.0, "SRU_Red.8.1", "Tester"),
    event(12, 14.0, "GameEnd", Result="Win"),
]


def api_answer(path, game_time, events=EVENTS):
    """What League's Live Client Data API answers at this moment of the game (None = not found)."""
    if path.endswith("gamestats"):
        return {"gameMode": "ARAM", "gameTime": game_time, "mapName": "Map12"}
    if path.endswith("eventdata"):
        return {"Events": [e for e in events if e["EventTime"] <= game_time]}
    if path.endswith("allgamedata"):
        return {"activePlayer": {"summonerName": "Tester#EUW", "riotId": "Tester#EUW", "riotIdGameName": "Tester"},
                "allPlayers": PLAYERS}
    return None


class Clock:
    """Stands in for the time module in the recorder's session: sleeping only moves the clock on."""
    now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def build() -> None:
    fresh_project()
    (PROJ / "config.json").write_text(json.dumps(test_config(PROJ, PORT)))
    # the same kind of picture and sound the recorder makes under test (see lolrec/capture.py), encoded once - but squeezed
    # harder (-crf): every browser suite copies it three times
    picture = fake_recording("library", [
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-t", str(LENGTH), "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-g", "60", "-crf", "36",
        "-vf", "setparams=colorspace=smpte170m:color_primaries=bt709:color_trc=iec61966-2-1:range=tv",
        "-c:a", "aac", "-b:a", "160k"])

    from lolrec import session                    # (the copy in PROJ)
    from lolrec.config import load_config
    clock = session.time = Clock()
    start = clock.now                             # game second 0

    class Api:
        def game_stats(self, **_):
            return api_answer("gamestats", clock.now - start)

        def events(self):
            return api_answer("eventdata", clock.now - start)["Events"]

        def all_game_data(self, **_):
            return api_answer("allgamedata", clock.now - start)

    class Recording:
        """The recorder, already done: the video, and when its first picture was."""
        rec_start = start - LEAD
        problem = audio_problem = None

        def watch(self):
            pass

        def trouble(self, game_seconds):
            return None

        def describe(self):
            return "(the test picture)"

        def stop(self):
            out = PROJ / "work" / "video.mp4"
            out.parent.mkdir(exist_ok=True)
            subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(picture), "-c", "copy", "-movflags", "+faststart",
                            str(out)], check=True, stdin=subprocess.DEVNULL)
            return out

        def discard(self):
            shutil.rmtree(PROJ / "work", ignore_errors=True)

    session.Session(load_config(), Api(), Recording()).run(Api().game_stats())

    # ---- two more games, so the library has some variety
    games, records = PROJ / "games", PROJ / "library" / "games"
    source = next(records.glob("*_KaiSa.json"))

    def clone(name, champion, started, result, change=None):
        game = json.loads(source.read_text(encoding="utf-8"))
        shutil.copy(games / game["video"]["file"], games / f"{name}.mp4")
        game.update(id=name, startedAt=started, result=result)
        game["video"]["file"] = f"{name}.mp4"
        game["players"][0]["champion"] = champion
        if change:
            change(game)
        (records / f"{name}.json").write_text(json.dumps(game), encoding="utf-8")

    clone("2026-12-05_20-10-00_Zed", "Zed", "2026-12-05T20:10:00", "Lose",
          lambda g: g.update(markers=[m for m in g["markers"] if m["type"] != "multikill"]))
    clone("2026-12-06_21-30-00_Ahri", "Ahri", "2026-12-06T21:30:00", "Win")
    print("library:", sorted(p.name for p in games.glob("*.mp4")))


if __name__ == "__main__":
    build()
