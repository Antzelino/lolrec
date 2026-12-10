# The slim ffmpeg

lolrec only uses a small part of ffmpeg (record a window with `gfxcapture`, encode with NVENC/AMF/QSV or x264, AAC sound, MKV/MP4,
cut clips, one JPEG thumbnail). The ready-made ffmpeg builds contain everything and are ~105 MB; this builds one with only that
part: **~11 MB**, no DLLs, only Windows' own system libraries. `build.py` puts it into `lolrec.exe` when it exists
(`build/ffmpeg/ffmpeg.exe`), otherwise it falls back to the big one of the imageio-ffmpeg package.

One-time setup (about 15 minutes, mostly downloading): install MSYS2 (`winget install MSYS2.MSYS2 --location C:\msys64`), then
run `setup.sh` inside it **twice** (the first run updates MSYS2 itself and closes the window):

    set MSYSTEM=MINGW64
    C:\msys64\usr\bin\bash.exe -lc "bash /c/<path to lolrec>/tools/ffmpeg-build/setup.sh"

Build (about 5 minutes; downloads the ffmpeg source once into `build/ffmpeg`):

    set MSYSTEM=MINGW64
    C:\msys64\usr\bin\bash.exe -lc "bash /c/<path to lolrec>/tools/ffmpeg-build/build.sh"

Then `py build.py` uses it. To try it with the tests without packaging: set `LOLREC_FFMPEG=<path>\ffmpeg.exe`.

**One change of our own:** `gfxcapture-pacing.patch` (applied by `build.sh`) makes the window capture take only the pictures it
needs from Windows, which costs the game fewer frames. Its first lines say how. After a new ffmpeg version, check that it still
applies.

**When lolrec starts using another ffmpeg feature** (a new filter, codec or format), it must be switched on in `build.sh`
(`--enable-filter=`, `--enable-decoder=` ...), or lolrec.exe fails with "no such filter/decoder". The `package` and `capture`
test suites show it (run them with the slim ffmpeg). The tests that *measure* videos use the complete ffmpeg on purpose.

**Licence:** it includes x264, so the ffmpeg is GPL. Nothing is sold, but when lolrec.exe is handed to other people, say so and
offer the sources (ffmpeg 9.0.2 from ffmpeg.org, x264 from MSYS2), `build.sh` and the patch.
