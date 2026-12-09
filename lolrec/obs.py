"""Start/stop OBS recordings through the OBS WebSocket (v5, built into OBS 28+)."""
from __future__ import annotations

import os
import time
from pathlib import Path


class ObsError(Exception):
    pass


class ObsController:
    def __init__(self, host: str, port: int, password: str):
        try:
            import obsws_python as obsws
        except ImportError as e:  # pragma: no cover
            raise ObsError("obsws-python is not installed (run setup.bat)") from e
        try:
            self.cl = obsws.ReqClient(host=host, port=port, password=password, timeout=5)
        except Exception as e:
            raise ObsError(
                f"could not connect to OBS at {host}:{port} - is OBS running with the "
                f"WebSocket server enabled and the right password saved in the viewer under Settings? ({e})"
            ) from e

    def version(self) -> str:
        try:
            v = self.cl.get_version()
            return f"OBS {v.obs_version} (WebSocket {v.obs_web_socket_version})"
        except Exception:
            return "OBS"

    def is_recording(self) -> bool:
        return bool(self.cl.get_record_status().output_active)

    def start(self) -> float:
        """Start recording; returns time.monotonic() at the moment OBS reports it is recording."""
        if self.is_recording():
            raise ObsError("OBS is already recording (not touching it)")
        try:
            self.cl.start_record()
        except Exception as e:
            raise ObsError(f"OBS refused to start recording: {e}") from e
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.is_recording():
                return time.monotonic()
            time.sleep(0.02)
        raise ObsError("OBS did not start recording within 10 seconds")

    def record_dir(self):
        try:
            return self.cl.get_record_directory().record_directory
        except Exception:
            return None

    def stop(self):
        """Stop recording; returns the output file path reported by OBS (or None)."""
        try:
            resp = self.cl.stop_record()
        except Exception as e:
            raise ObsError(f"OBS failed to stop recording: {e}") from e
        return getattr(resp, "output_path", None)

    def close(self) -> None:
        try:
            self.cl.disconnect()
        except Exception:
            pass


def wait_for_file(path, timeout: float = 90.0) -> None:
    """Wait until OBS has released the finished recording file."""
    path = str(path)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.rename(path, path)  # fails on Windows while another process holds the file
            return
        except OSError:
            time.sleep(0.5)


def newest_file(directory, since: float):
    """Fallback if OBS did not tell us the output path: newest video in its folder."""
    best = None
    try:
        for p in Path(directory).iterdir():
            if p.is_file() and p.suffix.lower() in {".mp4", ".mkv", ".mov", ".flv", ".ts"}:
                m = p.stat().st_mtime
                if m >= since and (best is None or m > best[0]):
                    best = (m, p)
    except OSError:
        return None
    return best[1] if best else None
