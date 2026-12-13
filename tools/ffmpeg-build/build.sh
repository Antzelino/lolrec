#!/bin/bash
# Builds the slim ffmpeg.exe lolrec needs (run inside MSYS2 MINGW64, after setup.sh):
#   MSYSTEM=MINGW64 C:\msys64\usr\bin\bash.exe -lc "bash /c/.../tools/ffmpeg-build/build.sh"
# Output: build/ffmpeg/ffmpeg.exe. Only what lolrec/capture.py, clips.py and the viewer use is switched on.
set -e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VER=9.0.2
W="$HERE/build/ffmpeg"
mkdir -p "$W"; cd "$W"
[ -f ffmpeg-$VER.tar.xz ] || curl -sSL -o ffmpeg-$VER.tar.xz https://ffmpeg.org/releases/ffmpeg-$VER.tar.xz
[ -d ffmpeg-$VER ] || tar xf ffmpeg-$VER.tar.xz
# our change to the window capture (see the patch's text): applied to a fresh copy of the one file it touches
tar xf ffmpeg-$VER.tar.xz ffmpeg-$VER/libavfilter/vsrc_gfxcapture_winrt.cpp
patch -d ffmpeg-$VER -p1 < "$HERE/tools/ffmpeg-build/gfxcapture-pacing.patch"
mkdir -p obj && cd obj
../ffmpeg-$VER/configure \
  --arch=x86_64 --target-os=mingw32 --pkg-config-flags=--static \
  --disable-everything --disable-autodetect --disable-doc --disable-debug --disable-network \
  --disable-ffplay --disable-ffprobe --disable-shared --enable-static --enable-ffmpeg \
  --enable-gpl --enable-libx264 \
  --enable-d3d11va --enable-ffnvcodec --enable-nvenc --enable-amf --enable-libvpl \
  --enable-protocol=file,pipe \
  --enable-indev=lavfi \
  --enable-demuxer=concat,lavfi,matroska,mov,pcm_s16le,pcm_f32le \
  --enable-muxer=matroska,mp4,null,image2,mjpeg \
  --enable-decoder=h264,aac,pcm_s16le,pcm_f32le,mjpeg,wrapped_avframe,rawvideo \
  --enable-encoder=libx264,h264_nvenc,h264_amf,h264_qsv,aac,mjpeg,wrapped_avframe,rawvideo,pcm_s16le \
  --enable-parser=h264,aac,mjpeg \
  --enable-bsf=h264_mp4toannexb,aac_adtstoasc,extract_extradata,null \
  --enable-filter=gfxcapture,testsrc2,setparams,scale,format,hwdownload,hwupload,hwmap,fps,null,anull,aresample,aformat,buffer,buffersink,abuffer,abuffersink,trim,atrim,setpts,asetpts,anullsrc \
  --extra-ldflags="-static" --extra-libs="-lstdc++ -lole32 -lcfgmgr32 -luuid -ladvapi32" --extra-cflags="-O2" || { tail -40 ffbuild/config.log; exit 1; }
make -j"$(nproc)"
strip ffmpeg.exe
cp ffmpeg.exe "$W/ffmpeg.exe"
ls -la "$W/ffmpeg.exe"
echo BUILD-DONE
