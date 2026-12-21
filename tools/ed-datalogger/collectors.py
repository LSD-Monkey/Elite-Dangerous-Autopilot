"""Collectors: Tastatur/Maus (nur bei fokussiertem Elite-Fenster) und ED-Dateien."""
import json
import sys
import threading
import time
from pathlib import Path


class Clock:
    """Gemeinsame Zeitbasis: t = Sekunden seit Sessionstart (monoton), ts = Unix-Zeit."""

    def __init__(self):
        self._p0 = time.perf_counter()
        self.wall0 = time.time()

    def now(self):
        return time.perf_counter() - self._p0

    def stamp(self, t=None):
        t = self.now() if t is None else t
        return {"t": round(t, 4), "ts": round(self.wall0 + t, 4)}


class JsonlWriter:
    def __init__(self, path):
        self._f = open(path, "a", encoding="utf-8")
        self._lock = threading.Lock()
        self.count = 0

    def write(self, rec):
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._f.write(line + "\n")
            self._f.flush()
            self.count += 1

    def close(self):
        with self._lock:
            self._f.close()


def foreground_title():
    """Titel des aktiven Fensters (nur Windows), sonst None."""
    if sys.platform != "win32":
        return None
    import ctypes
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    n = u.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(h, buf, n + 1)
    return buf.value


class KeyCollector:
    """Loggt Tasten (und optional Mausklicks), solange Elite Dangerous im Fokus ist.

    Nichts wird aufgezeichnet, wenn ein anderes Fenster aktiv ist. Ein Key-Up wird
    nur geloggt, wenn das Key-Down im Spiel erfasst wurde. Auto-Repeat wird verworfen.
    """

    def __init__(self, clock, keys_writer, events_writer, focus_filter=True,
                 mouse=False, title="elite - dangerous"):
        self.clock, self.keys, self.events = clock, keys_writer, events_writer
        self.focus_filter, self.mouse, self.title = focus_filter, mouse, title.lower()
        self._down = set()
        self._focused = None
        self._stop = threading.Event()
        self._listeners = []

    def _is_focused(self):
        if not self.focus_filter:
            return True
        t = foreground_title()
        return True if t is None else self.title in t.lower()

    @staticmethod
    def _name(key):
        from pynput import keyboard
        if isinstance(key, keyboard.Key):
            return key.name
        ch = getattr(key, "char", None)
        if ch and ch.isprintable():
            return ch.lower()
        return f"vk{getattr(key, 'vk', '?')}"

    def _log(self, kind, action, name, **extra):
        self.keys.write({**self.clock.stamp(), "type": kind, "action": action, "key": name, **extra})

    def _on_press(self, key):
        name = self._name(key)
        if name in self._down or not self._is_focused():
            return
        self._down.add(name)
        self._log("key", "down", name, vk=getattr(key, "vk", None))

    def _on_release(self, key):
        name = self._name(key)
        if name in self._down:
            self._down.discard(name)
            self._log("key", "up", name, vk=getattr(key, "vk", None))

    def _on_click(self, x, y, button, pressed):
        name = f"mouse_{button.name}"
        if pressed:
            if not self._is_focused():
                return
            self._down.add(name)
            self._log("mouse", "down", name, x=x, y=y)
        elif name in self._down:
            self._down.discard(name)
            self._log("mouse", "up", name, x=x, y=y)

    def _focus_loop(self):
        while not self._stop.wait(0.25):
            f = self._is_focused()
            if f != self._focused:
                self._focused = f
                self.events.write({**self.clock.stamp(), "type": "focus", "elite_focused": f,
                                   "title": foreground_title()})

    def start(self):
        from pynput import keyboard, mouse
        self._listeners.append(keyboard.Listener(on_press=self._on_press, on_release=self._on_release))
        if self.mouse:
            self._listeners.append(mouse.Listener(on_click=self._on_click))
        for l in self._listeners:
            l.start()
        threading.Thread(target=self._focus_loop, daemon=True).start()

    def stop(self):
        self._stop.set()
        for l in self._listeners:
            l.stop()


SNAPSHOT_FILES = ["NavRoute.json", "Cargo.json", "Market.json", "Outfitting.json",
                  "Shipyard.json", "ModulesInfo.json", "Backpack.json",
                  "ShipLocker.json", "FCMaterials.json"]


class EDFilesCollector:
    """Pollt Status.json, Journal.*.log und die übrigen JSON-Dateien des ED-Ordners."""

    def __init__(self, clock, ed_dir, status_w, journal_w, files_w, events_w, interval=0.05):
        self.clock, self.dir, self.interval = clock, Path(ed_dir), interval
        self.status_w, self.journal_w, self.files_w, self.events_w = status_w, journal_w, files_w, events_w
        self._stop = threading.Event()
        self._thread = None
        self._status_txt = None
        self._fstate = {}          # name -> (mtime_ns, size)
        self._jfile, self._joff, self._jbuf = None, 0, b""

    @staticmethod
    def _read_json(path):
        try:
            txt = path.read_text(encoding="utf-8")
            return txt, json.loads(txt)
        except (OSError, ValueError):
            return None, None      # fehlt oder wird gerade geschrieben -> nächster Zyklus

    def _poll_status(self, initial=False):
        txt, data = self._read_json(self.dir / "Status.json")
        if data is None or txt == self._status_txt:
            return
        self._status_txt = txt
        rec = {**self.clock.stamp(), "type": "status", "data": data}
        if initial:
            rec["initial"] = True
        self.status_w.write(rec)

    def _poll_files(self, initial=False):
        for name in SNAPSHOT_FILES:
            p = self.dir / name
            try:
                st = p.stat()
            except OSError:
                continue
            sig = (st.st_mtime_ns, st.st_size)
            if self._fstate.get(name) == sig:
                continue
            _, data = self._read_json(p)
            if data is None:
                continue
            self._fstate[name] = sig
            rec = {**self.clock.stamp(), "type": "file", "name": name, "data": data}
            if initial:
                rec["initial"] = True
            self.files_w.write(rec)

    def _poll_journal(self):
        try:
            files = list(self.dir.glob("Journal.*.log"))
            if not files:
                return
            latest = max(files, key=lambda p: p.stat().st_mtime)
            size = latest.stat().st_size
        except OSError:
            return
        if latest != self._jfile:
            first = self._jfile is None
            self._jfile, self._jbuf = latest, b""
            self._joff = size if first else 0     # beim Start nur neue Zeilen
            self.events_w.write({**self.clock.stamp(), "type": "journal_file", "name": latest.name})
        if size < self._joff:
            self._joff = 0
        if size == self._joff:
            return
        with open(latest, "rb") as f:
            f.seek(self._joff)
            chunk = f.read()
        self._joff += len(chunk)
        lines = (self._jbuf + chunk).split(b"\n")
        self._jbuf = lines.pop()                   # unvollständige letzte Zeile aufheben
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                ev = json.loads(ln.decode("utf-8"))
            except ValueError:
                ev = {"raw": ln.decode("utf-8", "replace")}
            self.journal_w.write({**self.clock.stamp(), "type": "journal", "data": ev})

    def _loop(self):
        while not self._stop.wait(self.interval):
            self._poll_status()
            self._poll_journal()
            self._poll_files()

    def start(self):
        self._poll_status(initial=True)
        self._poll_files(initial=True)
        self._poll_journal()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._poll_status()
        self._poll_journal()
        self._poll_files()
