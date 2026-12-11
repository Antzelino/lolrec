"""run_all puts this folder on PYTHONPATH, so Python runs this in every test process and in every program a test starts.
It writes down which of lolrec's files were really used (modules imported, scripts run, files read from the throw-away
copies of the app), so that the next run can leave out the suites whose files have not changed since they passed."""
import os
import sys


def _watch(out: str) -> None:
    tests = os.path.normcase(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    repo = os.path.dirname(tests)
    work = os.path.join(tests, ".work") + os.sep
    fd = os.open(out, os.O_WRONLY | os.O_APPEND | os.O_CREAT)     # opened once: writing to it raises no event of its own
    seen = set()

    def note(rel: str) -> None:
        if rel not in seen:
            seen.add(rel)
            os.write(fd, (rel + "\n").encode("utf-8"))

    def used_file(path) -> None:
        """A file that was read or run: noted if it is a test copy's copy of one of the project's files."""
        if not isinstance(path, str):
            return
        full = os.path.normcase(os.path.abspath(path))
        if full.startswith(work):
            rel = full[len(work):].partition(os.sep)[2]               # proj7\web\app.js -> web\app.js
            if rel and os.path.isfile(os.path.join(repo, rel)):
                note(rel.replace(os.sep, "/"))
        elif full.startswith(tests + os.sep):
            note("tests/" + full[len(tests) + 1:].replace(os.sep, "/"))

    def hook(event, args):
        try:
            if event == "import":
                parts = args[0].split(".")
                if parts[0] == "lolrec":
                    note("lolrec/__init__.py")          # the package itself runs with any of its modules
                    if len(parts) > 1:
                        note("/".join(parts) + ".py")
                elif len(parts) == 1 and os.path.isfile(os.path.join(tests, parts[0] + ".py")):
                    note(f"tests/{parts[0]}.py")
            elif event == "open":
                mode = args[1]
                if mode is None or not any(c in mode for c in "wax+"):
                    used_file(args[0])
            elif event == "cpython.run_file":
                used_file(args[0])
        except Exception:
            pass     # watching must never change what a test does

    sys.addaudithook(hook)


if os.environ.get("LOLREC_TEST_TRACE"):
    _watch(os.environ["LOLREC_TEST_TRACE"])
