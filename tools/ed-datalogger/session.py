"""Eine Aufnahme-Session = ein Ordner mit JSONL-Streams + meta.json."""
import json
import os
import platform
import shutil
import threading
from datetime import datetime
from pathlib import Path

from collectors import Clock, EDFilesCollector, JsonlWriter, KeyCollector

STREAMS = ["keys", "status", "journal", "files", "events"]


def default_ed_dir():
    home = os.environ.get("USERPROFILE") or str(Path.home())
    return Path(home) / "Saved Games" / "Frontier Developments" / "Elite Dangerous"


def find_bindings():
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return []
    d = Path(base) / "Frontier Developments" / "Elite Dangerous" / "Options" / "Bindings"
    return list(d.glob("*.binds")) if d.is_dir() else []


class Session:
    def __init__(self, out_root, ed_dir=None, keys=True, focus_filter=True, mouse=False):
        self.out_root, self.ed_dir = Path(out_root), Path(ed_dir or default_ed_dir())
        self.use_keys, self.focus_filter, self.mouse = keys, focus_filter, mouse
        self.dir = None
        self.clock = None
        self._collectors = []
        self._lock = threading.Lock()
        self.active = False

    def start(self):
        with self._lock:
            started = datetime.now()
            self.dir = self.out_root / started.strftime("%Y-%m-%d_%H-%M-%S")
            self.dir.mkdir(parents=True, exist_ok=False)
            self.clock = Clock()
            self.w = {n: JsonlWriter(self.dir / f"{n}.jsonl") for n in STREAMS}
            self.meta = {
                "started_iso": started.isoformat(timespec="milliseconds"),
                "started_ts": self.clock.wall0,
                "ed_dir": str(self.ed_dir),
                "platform": platform.platform(),
                "options": {"keys": self.use_keys, "focus_filter": self.focus_filter, "mouse": self.mouse},
                "video_path": None,
            }
            self._save_meta()
            bdir = self.dir / "bindings"
            for b in find_bindings():
                bdir.mkdir(exist_ok=True)
                shutil.copy2(b, bdir / b.name)
            self._collectors = [EDFilesCollector(self.clock, self.ed_dir, self.w["status"],
                                                 self.w["journal"], self.w["files"], self.w["events"])]
            if self.use_keys:
                self._collectors.append(KeyCollector(self.clock, self.w["keys"], self.w["events"],
                                                     self.focus_filter, self.mouse))
            for c in self._collectors:
                c.start()
            self.active = True
            self.log("session_start")
            return self.dir

    def log(self, type_, **fields):
        if self.active:
            self.w["events"].write({**self.clock.stamp(), "type": type_, **fields})

    def log_obs_sync(self, video_s, t_before, t_after, paused=False):
        """Video-Zeitstempel (aus OBS) <-> Session-Zeit. t = Mitte der Anfrage."""
        if self.active:
            t = (t_before + t_after) / 2
            self.w["events"].write({**self.clock.stamp(t), "type": "obs_sync", "video_s": video_s,
                                    "rtt_ms": round((t_after - t_before) * 1000, 2), "paused": paused})

    def stop(self, video_path=None):
        with self._lock:
            if not self.active:
                return None
            self.log("session_stop", video_path=video_path)
            self.active = False
            for c in self._collectors:
                c.stop()
            self.meta.update({
                "video_path": video_path,
                "duration_s": round(self.clock.now(), 3),
                "counts": {n: w.count for n, w in self.w.items()},
            })
            self._save_meta()
            for w in self.w.values():
                w.close()
            return self.dir

    def _save_meta(self):
        (self.dir / "meta.json").write_text(json.dumps(self.meta, indent=2), encoding="utf-8")
