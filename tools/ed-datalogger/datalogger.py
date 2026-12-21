#!/usr/bin/env python3
"""ED-Datalogger: sammelt Tasten + ED-Statusdateien, gekoppelt an die OBS-Aufnahme.

  python datalogger.py            # wartet auf OBS (Start/Stop der Aufnahme steuert die Session)
  python datalogger.py --manual   # sofort starten, Strg+C beendet
"""
import argparse
import os
import threading
import time
from pathlib import Path

from session import Session


def make_session(a):
    return Session(a.out, a.ed_dir, keys=not a.no_keys, focus_filter=not a.no_focus_filter, mouse=a.mouse)


def run_manual(a):
    s = make_session(a)
    print("Session:", s.start(), "- Strg+C beendet")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Beendet:", s.stop())


class ObsBridge:
    def __init__(self, a):
        self.a, self.session, self.lock, self.req = a, None, threading.Lock(), None

    def _start(self):
        with self.lock:
            if self.session and self.session.active:
                return
            self.session = make_session(self.a)
            print("Aufnahme gestartet -> Session:", self.session.start())
        self._sync()

    def _stop(self, path):
        with self.lock:
            if self.session and self.session.active:
                print("Aufnahme beendet ->", self.session.stop(video_path=path), "| Video:", path)

    def _sync(self):
        s = self.session
        if not (s and s.active and self.req):
            return
        t0 = s.clock.now()
        st = self.req.get_record_status()
        t1 = s.clock.now()
        if st.output_active:
            s.log_obs_sync(st.output_duration / 1000.0, t0, t1, bool(st.output_paused))

    # obsws-python ruft Handler anhand des Funktionsnamens auf
    def on_record_state_changed(self, data):
        state = data.output_state
        if state == "OBS_WEBSOCKET_OUTPUT_STARTED":
            self._start()
        elif state == "OBS_WEBSOCKET_OUTPUT_STOPPED":
            self._stop(getattr(data, "output_path", None))
        elif state in ("OBS_WEBSOCKET_OUTPUT_PAUSED", "OBS_WEBSOCKET_OUTPUT_RESUMED") and self.session:
            self.session.log("obs_" + state.rsplit("_", 1)[-1].lower())

    def _serve(self):
        import obsws_python as obs
        a = self.a
        self.req = obs.ReqClient(host=a.obs_host, port=a.obs_port, password=a.obs_password, timeout=3)
        ev = obs.EventClient(host=a.obs_host, port=a.obs_port, password=a.obs_password)
        ev.callback.register(self.on_record_state_changed)
        print(f"Mit OBS verbunden ({a.obs_host}:{a.obs_port}). Warte auf Aufnahme ...")
        if self.req.get_record_status().output_active:
            self._start()
        try:
            while True:
                time.sleep(1)
                self._sync()
        finally:
            ev.disconnect()

    def run(self):
        while True:
            try:
                self._serve()
            except KeyboardInterrupt:
                self._stop(None)
                return
            except Exception as e:
                print(f"OBS nicht erreichbar ({type(e).__name__}: {e}) - neuer Versuch in 3 s")
                self._stop(None)    # Verbindung weg: laufende Session sauber schließen
                try:
                    time.sleep(3)
                except KeyboardInterrupt:
                    return


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default="sessions", help="Zielordner für Sessions")
    p.add_argument("--ed-dir", default=None, help="ED-Ordner (Saved Games\\...\\Elite Dangerous)")
    p.add_argument("--manual", action="store_true", help="ohne OBS sofort loggen")
    p.add_argument("--obs-host", default="localhost")
    p.add_argument("--obs-port", type=int, default=4455)
    p.add_argument("--obs-password", default=os.environ.get("OBS_WS_PASSWORD", ""))
    p.add_argument("--no-keys", action="store_true", help="nur Dateien loggen")
    p.add_argument("--no-focus-filter", action="store_true", help="Tasten auch außerhalb von ED loggen (nicht empfohlen)")
    p.add_argument("--mouse", action="store_true", help="Mausklicks mitloggen")
    a = p.parse_args()
    Path(a.out).mkdir(parents=True, exist_ok=True)
    run_manual(a) if a.manual else ObsBridge(a).run()


if __name__ == "__main__":
    main()
