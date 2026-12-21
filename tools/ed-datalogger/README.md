# ED-Datalogger

Eigenständiges Tool (unabhängig von EDAP), das während einer OBS-Aufnahme mitschreibt:

| Datei | Inhalt |
|---|---|
| `keys.jsonl` | Tasten down/up (optional Mausklicks) – **nur wenn Elite im Fokus ist**, Auto-Repeat gefiltert |
| `status.jsonl` | jede Änderung von `Status.json` (Flags, Pips, Fuel, GuiFocus, ...) |
| `journal.jsonl` | neue Zeilen der aktuellen `Journal.*.log` |
| `files.jsonl` | Änderungen an NavRoute, Cargo, Market, Outfitting, Shipyard, ModulesInfo, Backpack, ShipLocker, FCMaterials |
| `events.jsonl` | Session-Start/-Stop, Fokuswechsel, OBS-Pause/Resume, **obs_sync** |
| `meta.json` | Startzeit, Videopfad, Anzahl Einträge je Stream |
| `bindings/` | Kopie deiner `.binds` (Aktion ↔ Taste) |

Jeder Eintrag hat `t` (Sekunden seit Sessionstart, monoton) und `ts` (Unix-Zeit).

## Synchronisation mit dem Video
Alle ~1 s fragt das Tool OBS nach der aktuellen Aufnahmedauer und schreibt `obs_sync`
(`video_s` ↔ `t`, inkl. Round-Trip-Zeit). Damit lässt sich jede Taste exakt einem Videoframe
zuordnen: `video_s = t + offset`, mit `offset` aus den `obs_sync`-Einträgen.

## Einrichtung (Windows)
1. `pip install -r requirements.txt`
2. OBS: *Werkzeuge → WebSocket-Servereinstellungen* → Server aktivieren (Port 4455), ggf. Passwort setzen.
3. `python datalogger.py --obs-password DEIN_PASSWORT` (oder Umgebungsvariable `OBS_WS_PASSWORD`) starten und laufen lassen.
4. Aufnahme in OBS starten → Session beginnt; Aufnahme stoppen → Session wird abgeschlossen (`sessions/<Datum_Zeit>/`).

Ohne OBS: `python datalogger.py --manual` (Strg+C beendet). Weitere Optionen: `--ed-dir`, `--out`, `--mouse`, `--no-keys`.

## Datenschutz
Tasten werden nur geloggt, solange das Fenster „Elite - Dangerous“ aktiv ist; bei anderen Fenstern
(Browser, Passwörter ...) wird nichts erfasst. Alles bleibt lokal.
