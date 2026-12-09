#!/bin/bash
# Run inside MSYS2 (MINGW64): installs the compiler and libraries the slim ffmpeg build needs.
set -e
pacman -Syu --noconfirm --ask 20 || true
pacman -S --noconfirm --needed base-devel git make diffutils pkgconf \
  mingw-w64-x86_64-gcc mingw-w64-x86_64-nasm mingw-w64-x86_64-pkgconf \
  mingw-w64-x86_64-x264 mingw-w64-x86_64-ffnvcodec-headers mingw-w64-x86_64-amf-headers mingw-w64-x86_64-libvpl \
  mingw-w64-x86_64-opus
echo SETUP-DONE
