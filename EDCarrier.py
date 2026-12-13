from __future__ import annotations

"""
Fleet Carrier Autojump (the CATS traversal system built into EDAP).

Flies a fleet carrier along a route of systems, like CATS (Carrier Administration and Traversal System):
- plots every carrier jump itself (carrier management -> navigation -> galaxy map -> set carrier destination) or asks
  the commander to plot it (manual mode, the system name is put on the clipboard). The galaxy map part is the same
  search as for the ship's route (EDGalaxyMap._search_system), recorded in game on 12/12/2026,
- confirms each step by the journal (CarrierJumpRequest / CarrierJumpCancelled / CarrierJump / CarrierStats /
  CarrierDepositFuel) instead of fixed waits only,
- refills the tritium depot from the ship's cargo after every jump (CATS key sequences, personal or squadron carrier),
- route time estimate (ETA), low tritium warning, tritium need of Spansh routes,
- Discord webhook messages (one message per jump or one message that is edited, with jump/maintenance stages),
- routes from a text list, a Spansh CSV, Spansh's fleet carrier router or the CATS installation on this PC,
- progress is saved after every jump, a stopped route resumes at the next system.

The key sequences use the CATS file format (configs/carrier_sequences/*.txt), one key per line:
    key        press the key, wait 0.1 s
    key-N      press the key, wait N s
    key:N      hold the key N s
Keys: w a s d space backspace q e escape up down left right enter tab 0-9 or any EDAP scancode name (Key_X).
w/a/s/d/space/backspace/q/e/4 are sent as the PRIMARY key of the matching Elite binding (UI_Up, UI_Left, ...), so
the sequences also work if the defaults were rebound.

Not built in from CATS: the power saving mode (closes and restarts the game between jumps) and the admin interface
via Frontier's CAPI (needs a Frontier login). The carrier status is taken from the journal instead.
"""

import csv
import io
import json
import os
import random
import re
import shutil
import threading
import time
from datetime import datetime, timezone, timedelta
from time import sleep

from EDlogger import logger

CONFIG_DIR = './configs'
SEQUENCE_DIR = os.path.join(CONFIG_DIR, 'carrier_sequences')
ROUTE_FILE = os.path.join(CONFIG_DIR, 'carrier_route.json')
POSITIONS_FILE = os.path.join(CONFIG_DIR, 'carrier_positions.json')
CATS_DIR = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'CATS')

REFUEL_MODES = ["Personal (first 8 items)", "Personal (after 8 items)", "Squadron"]

# AP.json settings of the carrier autojump (defaults, shown in Settings > Fleet Carrier)
CARRIER_DEFAULTS = {
    "CarrierAutoPlot": True,  # plot the jumps (False: ask the commander, system name on the clipboard)
    "CarrierRefuel": True,  # refill the tritium depot from the ship's cargo after every jump
    "CarrierRefuelMode": REFUEL_MODES[0],
    "CarrierTritiumSlot": 0,  # CATS 'tritium slot': presses to reach the tritium entry in the transfer list
    "CarrierRefuelDelay": 212,  # s after the departure until the refuel starts (services back online)
    "CarrierHangTimeout": 300,  # s without progress in a game step (plot, refuel) -> all the way back, new attempt
    "CarrierCooldown": 362,  # s after the departure before the next jump is plotted (jump + FSD cool down)
    "CarrierJumpInterval": 1320,  # s per jump for the route time estimate (15 min countdown + jump + cool down)
    "CarrierJumpTimeout": 600,  # s after the departure to wait for the 'CarrierJump' journal event
    "CarrierPlotRetries": 5,  # attempts to plot one jump
    "CarrierConfirmTimeout": 12,  # s to wait for 'CarrierJumpRequest' after pressing the jump button
    "CarrierLowTritium": 100,  # warn below this tritium level in the depot
    "CarrierJumpButtonText": "CARRIER DESTINATION",  # OCR text of the jump button in the carrier galaxy map
    "CarrierUseOCRButton": True,  # not lit at the click position: look for the jump button by OCR
    "CarrierDiscordWebhook": "",
    "CarrierDiscordSingleMessage": False,  # edit one Discord message instead of posting one per jump
    "CarrierDiscordImage": "",  # optional image URL for the Discord messages
}

# Pixel positions in the Elite window (CATS resolution table, measured in game by the CATS users). 3440x1440 jump:
# the mouse position on SET CARRIER DESTINATION in the recording of 12/12/2026 (video 1280x720, game 3440x1440
# in rows 100-633: x 922.5 / 0.3709, y (289.5 - 100) / 0.3708).
# search = search field of the carrier galaxy map, suggestion = 1st search result, jump = jump button.
DEFAULT_POSITIONS = {
    "1920x1080": {"search": [930, 115], "suggestion": [930, 150], "jump": [1496, 400]},
    "3440x1440": {"search": [1682, 160], "suggestion": [1682, 204], "jump": [2487, 511]},  # jump: recording
    "5120x1440": {"search": [2538, 160], "suggestion": [2538, 204], "jump": [3372, 504]},
    "3620x2036": {"search": [1752, 232], "suggestion": [1752, 294], "jump": [2965, 723]},
    "2560x1600": {"search": [1219, 245], "suggestion": [1219, 287], "jump": [2090, 586]},
}

# Default key sequences (CATS format, the ones CATS 3.2 ships with)
DEFAULT_SEQUENCES = {
    "jump_nav_1.txt": "space-5\nd\ns\nd\nspace-6\ns\nspace\nspace-4",
    "jump_fail.txt": "backspace\nbackspace\nbackspace-5\nbackspace\nbackspace\nbackspace-5\nw\nw\nw\nw\nw\ns",
    "restock_fc.txt": "space-5\ns\ns\nspace-3\nspace-2\nw\nspace-2\nbackspace\ns\nspace\nbackspace",
    "open_cargo_transfer.txt": "4\ne\ne\ne\ne\nd\nw\nd\nspace",
    "restock_cargo.txt": "a:10\nspace\nspace\nbackspace\nq\nq\nq\nq\n4",
    "squadron/jump_nav_1.txt": "space-5\nd\ns\nd\ns\nspace-6\ns\nspace\nspace-4",
    "squadron/open_cargo_transfer.txt": "space-5\nd\nd\nspace-5\nw:5\ns\ns\ns\nspace\nd",
    "squadron/restock_cargo.txt": "space-3\nw\nw\nd:6\ns\ns\nspace-4\nbackspace",
}

# CATS key -> Elite binding (the CATS sequences assume the default keyboard binds)
KEY_TO_BINDING = {
    'w': 'UI_Up', 's': 'UI_Down', 'a': 'UI_Left', 'd': 'UI_Right', 'space': 'UI_Select', 'backspace': 'UI_Back',
    'e': 'CycleNextPanel', 'q': 'CyclePreviousPanel', '4': 'FocusRightPanel',
}
KEY_TO_SCANCODE_NAME = {
    'w': 'Key_W', 's': 'Key_S', 'a': 'Key_A', 'd': 'Key_D', 'space': 'Key_Space', 'backspace': 'Key_Backspace',
    'e': 'Key_E', 'q': 'Key_Q', 'escape': 'Key_Escape', 'esc': 'Key_Escape', 'enter': 'Key_Enter',
    'return': 'Key_Enter', 'tab': 'Key_Tab', 'up': 'Key_UpArrow', 'down': 'Key_DownArrow',
    'left': 'Key_LeftArrow', 'right': 'Key_RightArrow',
}

# Discord stages (shown as a check list in the message)
JUMP_STAGES = ["Waiting", "Jump locked", "Lockdown protocol active", "Powering FSD", "Initiating FSD",
               "Entering hyperspace", "Traversing hyperspace", "Exiting hyperspace", "FSD cooling down",
               "Jump complete"]
# (seconds before the departure, stage index)
JUMP_STAGE_TIMES = [(600, 1), (200, 2), (144, 3), (90, 4), (30, 5), (0, 6)]


class CarrierHang(Exception):
    """ Raised into the engine thread by the carrier watchdog: a step in the game made no progress for
    CarrierHangTimeout seconds. Not a stop: the carrier assist goes back to the docking menu and tries again. """


def is_interrupt(exc: BaseException) -> bool:
    """ True for EDAP's stop request (EDAP_Interrupt and subclasses) and the carrier watchdog (CarrierHang) - must
    never be swallowed. ED_AP is not imported here (circular import). """
    return any(c.__name__ in ('EDAP_Interrupt', 'CarrierHang') for c in type(exc).__mro__)


def _exc_names(exc: BaseException) -> set[str]:
    return {c.__name__ for c in type(exc).__mro__}


def async_raise(thread: threading.Thread, exc_type) -> bool:
    """ Raises exc_type in another thread (like ED_AP.ctype_async_raise). """
    import ctypes
    tid = thread.ident
    if tid is None or not thread.is_alive():
        return False
    n = ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(tid), ctypes.py_object(exc_type))
    if n > 1:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(tid), None)
        return False
    return n == 1


# ----------------------------------------------------------------------------------------------------------------------
# Key sequences
# ----------------------------------------------------------------------------------------------------------------------
def parse_sequence(text: str) -> list[tuple[str, str, float]]:
    """ Parses a CATS key sequence. Returns [(action, key, value)], action 'press' (value = wait after) or
    'hold' (value = hold time). Empty lines and lines starting with '#' are ignored. """
    steps = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if ':' in line:
            key, val = line.split(':', 1)
            steps.append(('hold', key.strip().lower(), float(val)))
        elif '-' in line and not line.startswith('-'):
            key, val = line.rsplit('-', 1)
            steps.append(('press', key.strip().lower(), float(val)))
        else:
            steps.append(('press', line.lower(), 0.1))
    return steps


def ensure_default_sequences(seq_dir: str = SEQUENCE_DIR):
    """ Writes the default sequences that do not exist yet (own edits are kept). """
    for name, text in DEFAULT_SEQUENCES.items():
        path = os.path.join(seq_dir, name)
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)


def load_sequence(name: str, squadron: bool = False, seq_dir: str = SEQUENCE_DIR) -> list[tuple[str, str, float]]:
    """ Loads a sequence; for a squadron carrier the squadron version is used if there is one. """
    ensure_default_sequences(seq_dir)
    candidates = ([os.path.join(seq_dir, 'squadron', name)] if squadron else []) + [os.path.join(seq_dir, name)]
    for path in candidates:
        if os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as f:
                return parse_sequence(f.read())
    raise FileNotFoundError(f"Key sequence '{name}' not found in {seq_dir}")


class SequencePlayer:
    """ Plays CATS key sequences with EDAP's key sender (waits for the Elite focus, interruptible). """

    def __init__(self, keys, randomness: bool = False):
        self.keys = keys
        self.randomness = randomness
        self._primary_cache = {}

    def _scancode(self, key: str) -> int | None:
        from directinput import SCANCODE
        binding = KEY_TO_BINDING.get(key)
        if binding:
            if binding not in self._primary_cache:
                sc = None
                try:
                    sc = self.keys.get_primary_scancode(binding)
                except Exception as e:
                    logger.debug(f"carrier: primary key of {binding}: {e}")
                if sc is None and self.keys.has_binding(binding):
                    sc = self.keys.keys[binding]['key']
                self._primary_cache[binding] = sc
            if self._primary_cache[binding] is not None:
                return self._primary_cache[binding]
        name = KEY_TO_SCANCODE_NAME.get(key)
        if name is None:
            if key.startswith('key_'):
                name = 'Key_' + key[4:].capitalize() if len(key) > 5 else 'Key_' + key[4:].upper()
                # exact name lookup (case insensitive)
                for k in SCANCODE:
                    if k.lower() == key:
                        name = k
                        break
            elif len(key) == 1:
                name = 'Key_' + key.upper()
        return SCANCODE.get(name) if name else None

    def _wait(self, secs: float):
        if self.randomness:
            secs += random.random() * 0.5
        end = time.monotonic() + secs
        while time.monotonic() < end:
            sleep(min(0.05, max(0.0, end - time.monotonic())))

    def press(self, key: str, hold: float = 0.12):
        from directinput import PressKey, ReleaseKey
        sc = self._scancode(key)
        if sc is None:
            raise ValueError(f"Unknown key '{key}' in a carrier key sequence")
        self.keys.wait_for_focus()
        PressKey(sc)
        try:
            self._wait_plain(hold)
        finally:
            ReleaseKey(sc)

    @staticmethod
    def _wait_plain(secs: float):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            sleep(min(0.05, max(0.0, end - time.monotonic())))

    def play(self, steps: list[tuple[str, str, float]], name: str = ''):
        logger.debug(f"carrier: key sequence {name}: {steps}")
        for action, key, value in steps:
            if action == 'hold':
                self.press(key, hold=value)
                self._wait(0.1)
            else:
                self.press(key)
                self._wait(value)


# ----------------------------------------------------------------------------------------------------------------------
# Route
# ----------------------------------------------------------------------------------------------------------------------
class CarrierRoute:
    """ Route of the carrier: systems (with tritium use per jump if known, from Spansh) and the progress. """

    def __init__(self, systems: list[dict] | None = None, index: int = 0, source: str = ''):
        self.systems = systems or []  # [{'name': str, 'fuel': int|None, 'distance': float|None}]
        self.index = index  # next system to jump to
        self.source = source

    # --- persistence
    @classmethod
    def load(cls, path: str = ROUTE_FILE) -> 'CarrierRoute':
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return cls(data.get('systems', []), int(data.get('index', 0)), data.get('source', ''))
        except FileNotFoundError:
            return cls()
        except Exception as e:
            logger.warning(f"carrier route file {path}: {e}")
            return cls()

    def save(self, path: str = ROUTE_FILE):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'systems': self.systems, 'index': self.index, 'source': self.source}, f, indent=2)
        os.replace(tmp, path)

    # --- access
    @property
    def names(self) -> list[str]:
        return [s['name'] for s in self.systems]

    @property
    def destination(self) -> str:
        return self.systems[-1]['name'] if self.systems else ''

    def remaining(self) -> int:
        return max(0, len(self.systems) - self.index)

    def set_names(self, names: list[str]):
        """ New list of systems (e.g. edited in the GUI). Known tritium/distance values are kept. """
        old = {s['name'].upper(): s for s in self.systems}
        self.systems = [dict(old.get(n.upper(), {'name': n, 'fuel': None, 'distance': None}), name=n)
                        for n in names]
        self.index = min(self.index, len(self.systems))

    def tritium_needed(self, from_index: int | None = None) -> int | None:
        """ Tritium for the rest of the route, None if not known for every jump. """
        part = self.systems[self.index if from_index is None else from_index:]
        if not part or any(s.get('fuel') is None for s in part):
            return None
        return int(sum(s['fuel'] for s in part))

    def eta(self, jump_interval: float, next_departure: datetime | None = None,
            now: datetime | None = None) -> datetime | None:
        """ Estimated arrival: next departure (or now + 15 min) + 1 interval per further jump + ~1 min jump. """
        n = self.remaining()
        if n <= 0:
            return None
        now = now or datetime.now(timezone.utc)
        first = next_departure if next_departure and next_departure > now else now + timedelta(seconds=900)
        return first + timedelta(seconds=jump_interval * (n - 1) + 60)


def clean_system_names(lines) -> list[str]:
    out = []
    for line in lines:
        name = str(line).strip().strip('"').strip()
        if name:
            out.append(name)
    return out


def parse_route_text(text: str) -> list[dict]:
    """ Plain list, one system per line. A Spansh CSV pasted as text is recognised too. """
    first = text.lstrip().splitlines()[0] if text.strip() else ''
    if 'System Name' in first and ',' in first:
        return parse_spansh_csv(text)
    return [{'name': n, 'fuel': None, 'distance': None} for n in clean_system_names(text.splitlines())]


def parse_spansh_csv(text: str) -> list[dict]:
    """ CSV of Spansh's fleet carrier router ("System Name","Distance","Distance Remaining","Tritium in tank",
    "Tritium in market","Fuel Used","Icy Ring","Pristine","Restock Tritium"). The 1st line is the start system. """
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    rows = list(reader)
    if not rows or 'System Name' not in (reader.fieldnames or []):
        raise ValueError("Not a Spansh fleet carrier CSV (column 'System Name' missing).")
    systems = []
    for i, row in enumerate(rows):
        name = (row.get('System Name') or '').strip()
        if not name:
            continue
        dist = _to_float(row.get('Distance'))
        fuel = _to_float(row.get('Fuel Used'))
        if i == 0 and (dist in (None, 0.0)):
            continue  # start system (distance 0)
        systems.append({'name': name, 'fuel': int(fuel) if fuel is not None else None, 'distance': dist})
    return systems


def _to_float(v) -> float | None:
    try:
        return float(str(v).replace(',', '').strip())
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------------------------------------------------
# Spansh fleet carrier router
# ----------------------------------------------------------------------------------------------------------------------
def spansh_carrier_route(source: str, destinations: list[str], capacity_used: int = 0, timeout: float = 180,
                         progress_cb=None) -> list[dict]:
    """ Plots a route with Spansh's fleet carrier router. Returns the systems after the start system with the
    tritium use per jump. """
    import requests
    data = [('source', source), ('capacity_used', str(int(capacity_used))), ('calculate_starting_fuel', '1')]
    data += [('destinations', d) for d in destinations]
    r = requests.post('https://spansh.co.uk/api/fleetcarrier/route', data=data, timeout=30)
    r.raise_for_status()
    job = r.json().get('job')
    if not job:
        raise RuntimeError(f"Spansh: no job id ({r.text[:200]})")
    start = time.time()
    while time.time() - start < timeout:
        sleep(3)
        if progress_cb:
            progress_cb(f"Spansh is plotting the route ({time.time() - start:.0f} s)...")
        res = requests.get(f'https://spansh.co.uk/api/results/{job}', timeout=30)
        js = res.json()
        if js.get('error'):
            raise RuntimeError(f"Spansh: {js['error']}")
        if js.get('state') in ('started', 'unstarted', 'queued'):
            continue
        jumps = (js.get('result') or {}).get('jumps') or []
        if not jumps:
            raise RuntimeError("Spansh: no route found.")
        out = []
        for j in jumps[1:]:
            out.append({'name': j.get('name', ''), 'fuel': j.get('fuel_used'), 'distance': j.get('distance')})
        return out
    raise TimeoutError("Spansh did not answer in time.")


# ----------------------------------------------------------------------------------------------------------------------
# CATS import
# ----------------------------------------------------------------------------------------------------------------------
def import_from_cats(cats_dir: str = CATS_DIR) -> dict:
    """ Reads route, settings and key sequences of a CATS installation. Returns
    {'route': [names], 'settings': {AP.json key: value}, 'sequences': n copied, 'carriers': [carrier data]}. """
    tdir = os.path.join(cats_dir, 'CATS')
    if not os.path.isdir(tdir):
        raise FileNotFoundError(f"No CATS installation found in {cats_dir}")
    result = {'route': [], 'settings': {}, 'sequences': 0, 'carriers': []}

    txt = _read_kv(os.path.join(tdir, 'settings.txt'))
    ini = _read_kv(os.path.join(cats_dir, 'settings', 'settings.ini'))
    route_file = txt.get('route_file', 'route.txt') or 'route.txt'
    route_path = route_file if os.path.isabs(route_file) else os.path.join(tdir, route_file)
    if os.path.isfile(route_path):
        with open(route_path, 'r', encoding='utf-8') as f:
            result['route'] = clean_system_names(f.read().splitlines())

    s = result['settings']
    if 'webhook_url' in txt:
        s['CarrierDiscordWebhook'] = txt['webhook_url']
    if txt.get('tritium_slot', '').strip().lstrip('-').isdigit():
        s['CarrierTritiumSlot'] = int(txt['tritium_slot'])
    if 'auto-plot-jumps' in ini:
        s['CarrierAutoPlot'] = ini['auto-plot-jumps'].lower() == 'true'
    if 'disable-refuel' in ini:
        s['CarrierRefuel'] = ini['disable-refuel'].lower() != 'true'
    if ini.get('refuel-mode', '').isdigit():
        s['CarrierRefuelMode'] = REFUEL_MODES[min(int(ini['refuel-mode']), 2)]
    if 'single-discord-message' in ini:
        s['CarrierDiscordSingleMessage'] = ini['single-discord-message'].lower() == 'true'

    # key sequences: CATS' own (they may have been adapted by the commander)
    src = os.path.join(tdir, 'sequences')
    if os.path.isdir(src):
        for root, _dirs, files in os.walk(src):
            for fn in files:
                if not fn.endswith('.txt') or fn in ('close_game.txt', 'start_game.txt'):
                    continue
                rel = os.path.relpath(os.path.join(root, fn), src)
                dst = os.path.join(SEQUENCE_DIR, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(root, fn), dst)
                result['sequences'] += 1

    # carrier data of the admin interface (Frontier CAPI export), only read
    cdir = os.path.join(cats_dir, 'carriers')
    if os.path.isdir(cdir):
        for fn in os.listdir(cdir):
            if fn.endswith('.json'):
                try:
                    with open(os.path.join(cdir, fn), 'r', encoding='utf-8') as f:
                        c = json.load(f)
                    result['carriers'].append(carrier_from_capi(c))
                except Exception as e:
                    logger.debug(f"CATS carrier {fn}: {e}")
    return result


def carrier_from_capi(c: dict) -> dict:
    """ Short summary of a Frontier CAPI carrier export (as CATS stores it). """
    name = c.get('name', {})
    vanity = name.get('vanityName', '')
    try:
        vanity = bytes.fromhex(vanity).decode('utf-8', errors='replace').strip()
    except ValueError:
        pass
    trit_cargo = sum(int(x.get('qty', 0)) for x in c.get('cargo', []) or [] if x.get('commodity') == 'Tritium')
    cap = c.get('capacity', {}) or {}
    return {'name': vanity, 'callsign': name.get('callsign', ''), 'system': c.get('currentStarSystem', ''),
            'fuel': int(c.get('fuel', 0) or 0), 'tritium_cargo': trit_cargo, 'balance': c.get('balance'),
            'free_space': cap.get('freeSpace'), 'state': c.get('state', '')}


def _read_kv(path: str) -> dict:
    out = {}
    try:
        with open(path, 'r', encoding='utf-8') as f:
            for line in f:
                if '=' in line:
                    k, v = line.split('=', 1)
                    out[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    return out


# ----------------------------------------------------------------------------------------------------------------------
# Journal
# ----------------------------------------------------------------------------------------------------------------------
def parse_journal_time(ts: str) -> datetime | None:
    try:
        return datetime.strptime(ts, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


class CarrierJournal:
    """ Follows the newest journal and keeps the carrier state. Own file handle, safe to use in any thread. """

    def __init__(self, journal_dir: str):
        self.journal_dir = journal_dir
        self._path = None
        self._pos = 0
        self._lock = threading.Lock()
        self.request = None  # {'system', 'departure', 'time', 'carrier_id'} of the last CarrierJumpRequest
        self.cancelled_at = None
        self.last_jump = None  # {'system', 'time', 'carrier_id'}
        self.location_by_id = {}  # carrier id -> star system of the carrier (CarrierJump / CarrierLocation)
        self.carriers = {}  # CarrierID -> last CarrierStats (a commander can have a personal and a squadron carrier)
        self.fuel_by_id = {}  # carrier id -> tritium in the depot as the game last reported it
        # The game takes the tritium at the jump, but reports the new level (CarrierStats) only when carrier
        # management is opened: until then the reported level is one jump behind (12/12/2026: 511 shown after the
        # jump to Iowhaik JM-W, real 458). Jumps since the last report are counted and the usage per jump is learned
        # from the reports before and after a jump (squadron carrier PAXG: 53 t every jump).
        # Usage depends on the jump distance: 5 t + distance x rate, rounded up (PAXG, 3732 t used: 483.62 ly 52 t,
        # 499.7 ly 53 t, a short jump 12 t -> rate ~0.096 t/ly). Distances from the StarPos of CarrierJump.
        self.jumps_since_report = {}  # carrier id -> [{'system', 'distance'}] jumps since the last fuel report
        self.usage_by_id = {}  # carrier id -> tritium of the last jump seen (when the distance is unknown)
        self.rate_by_id = {}  # carrier id -> learned tritium per ly
        self.rate_bounds = {}  # carrier id -> (low, high): the rate that explains all jumps seen
        self.pos_by_id = {}  # carrier id -> StarPos of the carrier's system
        self.route_fuel = {}  # SYSTEM NAME -> tritium of the jump to it (route), used before anything is learned
        self.route_distance = {}  # SYSTEM NAME -> distance of the jump to it (route)
        self.carrier_id = None  # the carrier in use: last jump request, carrier stats or docked carrier
        self.last_deposit = None  # {'amount', 'total', 'time', 'carrier_id'}
        self.last_cargo_transfer = None  # {'time', 'transfers': [{'Type', 'Count', 'Direction'}]}
        self.station_name = ''
        self.station_type = ''
        self.events_seen = 0

    def _latest(self) -> str | None:
        try:
            logs = [os.path.join(self.journal_dir, f) for f in os.listdir(self.journal_dir)
                    if f.startswith('Journal.') and f.endswith('.log')]
        except OSError:
            return None
        return max(logs, key=os.path.getmtime) if logs else None

    def prime(self, max_files: int = 10):
        """ Reads the last journals once to know the current carrier state (pending jump, fuel, tritium per jump;
        10 journals: 0.07 s, enough long jumps to learn the rate). """
        try:
            logs = sorted((os.path.join(self.journal_dir, f) for f in os.listdir(self.journal_dir)
                           if f.startswith('Journal.') and f.endswith('.log')), key=os.path.getmtime)
        except OSError:
            logs = []
        for path in logs[-max_files:]:
            self._path, self._pos = path, 0
            self.poll(switch=False)

    def poll(self, switch: bool = True) -> list[dict]:
        """ Reads new events. Returns them (also processed into the state). """
        with self._lock:
            if switch:
                latest = self._latest()
                if latest and latest != self._path:
                    self._path, self._pos = latest, 0
            if not self._path:
                return []
            try:
                with open(self._path, 'rb') as f:
                    f.seek(self._pos)
                    data = f.read()
            except OSError:
                return []
            # only complete lines
            end = data.rfind(b'\n')
            if end < 0:
                return []
            self._pos += end + 1
            events = []
            for line in data[:end].decode('utf-8', errors='ignore').splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                self._process(ev)
                events.append(ev)
            return events

    @property
    def stats(self) -> dict:
        return self.carriers.get(self.carrier_id, {}) if self.carrier_id is not None else {}

    @property
    def fuel(self) -> int | None:
        """ Tritium in the depot now: the last reported level minus the jumps made since (estimated). """
        return self.fuel_info()['fuel']

    def ship_tritium(self) -> int | None:
        """ Tritium in the ship's cargo (Cargo.json, written by the game), None if unknown. """
        try:
            with open(os.path.join(self.journal_dir, 'Cargo.json'), 'r', encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        if data.get('Vessel', 'Ship') != 'Ship':
            return None
        return sum(int(i.get('Count', 0)) for i in data.get('Inventory', []) if str(i.get('Name', '')).lower() == 'tritium')

    def fuel_info(self, carrier_id=None) -> dict:
        """ {'fuel', 'reported', 'estimated' (jumps since the report are subtracted), 'jumps', 'per_jump'}. """
        cid = self.carrier_id if carrier_id is None else carrier_id
        rep_fuel = self.fuel_by_id.get(cid) if cid is not None else None
        jumps = list(self.jumps_since_report.get(cid, [])) if cid is not None else []
        info = {'fuel': rep_fuel, 'reported': rep_fuel, 'estimated': False, 'jumps': len(jumps),
                'per_jump': self.usage_by_id.get(cid)}
        if rep_fuel is None or not jumps:
            return info
        used = 0
        for j in jumps:
            u = self.jump_usage(cid, j['system'], j.get('distance'))
            if u is None:
                return info  # usage unknown: the reported level, not estimated
            used += int(u)
        info.update(fuel=max(0, rep_fuel - used), estimated=True)
        return info

    def jump_usage(self, cid, system: str, distance: float | None = None) -> int | None:
        """ Estimated tritium of one jump: learned rate x distance (journal or route distance), else the usage of
        the last jump seen, else the route's value. """
        import math
        if distance is None:
            distance = self.route_distance.get(str(system).upper())
        rate = self.rate_by_id.get(cid)
        if rate is not None and distance:
            return int(math.ceil(5 + float(distance) * rate - 1e-9))
        if self.usage_by_id.get(cid) is not None:
            return self.usage_by_id[cid]
        return self.route_fuel.get(str(system).upper())

    def _carrier_moved(self, cid, system: str, t):
        """ The carrier is in 'system' (CarrierJump / CarrierLocation): a jump if it was somewhere else before.
        CarrierLocation is also written at login without a jump. """
        if cid is None or not system:
            return
        before = self.location_by_id.get(cid)
        moved = before is not None and before.upper() != system.upper()
        if before is None and self.request is not None and self.request.get('carrier_id') in (None, cid) \
                and str(self.request.get('system', '')).upper() == system.upper():
            moved = True  # first event read: it is the destination of the last jump request
        self.location_by_id[cid] = system
        if moved and cid in self.fuel_by_id:
            self.jumps_since_report.setdefault(cid, []).append({'system': system, 'distance': None})

    def _carrier_pos(self, cid, system: str, star_pos):
        """ StarPos of the carrier's system; on a jump the distance is added to the jump (CarrierLocation comes
        about a minute before CarrierJump and has no StarPos). """
        import math
        if cid is None or not star_pos or len(star_pos) != 3:
            return
        old = self.pos_by_id.get(cid)
        if old is not None and old[0] != system:
            d = math.dist(old[1], star_pos)
            for j in reversed(self.jumps_since_report.get(cid, [])):
                if str(j['system']).upper() == str(system).upper():
                    if j.get('distance') is None:
                        j['distance'] = round(d, 2)
                    break
        self.pos_by_id[cid] = (system, list(star_pos))

    def _fuel_report(self, cid, level, learn: bool):
        """ New tritium level from the game. With 'learn' (CarrierStats) the usage of the jumps since the last
        report is learned. """
        jumps = self.jumps_since_report.get(cid, [])
        before = self.fuel_by_id.get(cid)
        if learn and before is not None and len(jumps) == 1:
            used = before - level
            if 1 <= used <= 200:
                self.usage_by_id[cid] = used
                d = jumps[0].get('distance')
                if d and d >= 100 and used > 5:  # long jumps only: the rounding weighs less
                    # ceil(5 + d x rate) = used  <=>  (used - 6) / d < rate <= (used - 5) / d. All jumps together
                    # narrow it down (one jump alone: 499.73 ly gave 54 t instead of 53 t)
                    lo, hi = (used - 6) / float(d), (used - 5) / float(d)
                    old = self.rate_bounds.get(cid)
                    if old is not None and max(lo, old[0]) < min(hi, old[1]):
                        lo, hi = max(lo, old[0]), min(hi, old[1])
                    self.rate_bounds[cid] = (lo, hi)  # no overlap (cargo changed): this jump only
                    self.rate_by_id[cid] = (lo + hi) / 2
        self.fuel_by_id[cid] = level
        self.jumps_since_report[cid] = []

    @property
    def carrier_type(self) -> str:
        """ 'FleetCarrier', 'SquadronCarrier' or '' of the carrier in use. """
        s = self.stats
        if s.get('CarrierType'):
            return s['CarrierType']
        if self.request and self.request.get('carrier_type') and self.request.get('carrier_id') == self.carrier_id:
            return self.request['carrier_type']
        return ''

    def _process(self, ev: dict):
        e = ev.get('event')
        t = parse_journal_time(ev.get('timestamp'))
        cid = ev.get('CarrierID')
        self.events_seen += 1
        if e == 'CarrierJumpRequest':
            self.request = {'system': ev.get('SystemName', ''), 'body': ev.get('Body', ''),
                            'departure': parse_journal_time(ev.get('DepartureTime')), 'time': t,
                            'carrier_id': cid, 'carrier_type': ev.get('CarrierType', '')}
            self.cancelled_at = None
            if cid is not None:
                self.carrier_id = cid
        elif e == 'CarrierJumpCancelled':
            if cid is None or self.request is None or self.request.get('carrier_id') in (None, cid):
                self.cancelled_at = t or datetime.now(timezone.utc)
        elif e == 'CarrierJump':
            # the commander is on board; MarketID of the station = CarrierID
            self.last_jump = {'system': ev.get('StarSystem', ''), 'time': t, 'event': e,
                              'carrier_id': ev.get('MarketID')}
            self._carrier_moved(ev.get('MarketID'), ev.get('StarSystem', ''), t)
            self._carrier_pos(ev.get('MarketID'), ev.get('StarSystem', ''), ev.get('StarPos'))
        elif e == 'CarrierLocation':
            self.last_jump = {'system': ev.get('StarSystem', ''), 'time': t, 'event': e, 'carrier_id': cid}
            self._carrier_moved(cid, ev.get('StarSystem', ''), t)
        elif e in ('Docked', 'Location') and ev.get('StationType') == 'FleetCarrier' and ev.get('MarketID'):
            if ev.get('StarSystem'):
                self.location_by_id[ev['MarketID']] = ev['StarSystem']
                self._carrier_pos(ev['MarketID'], ev['StarSystem'], ev.get('StarPos'))
        elif e == 'CarrierStats':
            if cid is not None:
                self.carriers[cid] = ev
                if ev.get('FuelLevel') is not None:
                    self._fuel_report(cid, int(ev['FuelLevel']), learn=True)
                self.carrier_id = cid
        elif e == 'CargoTransfer':
            self.last_cargo_transfer = {'time': t, 'transfers': ev.get('Transfers', [])}
        elif e == 'CarrierDepositFuel':
            if cid is not None and ev.get('Total') is not None:
                if ev.get('Amount') is not None:
                    # level before the deposit = Total - Amount: learn the jumps since the last report from it too
                    # (12/12/2026: estimated 947 t, the deposit of 54 t to 1000 t shows 946 t)
                    self._fuel_report(cid, int(ev['Total']) - int(ev['Amount']), learn=True)
                self._fuel_report(cid, int(ev['Total']), learn=False)
            self.last_deposit = {'amount': ev.get('Amount'), 'total': ev.get('Total'), 'time': t, 'carrier_id': cid}
        elif e == 'Docked':
            self.station_name = ev.get('StationName', '')
            self.station_type = ev.get('StationType', '')
            if self.station_type in ('FleetCarrier', 'SquadronCarrier') and ev.get('MarketID') in self.carriers:
                self.carrier_id = ev['MarketID']
        elif e == 'Undocked':
            self.station_name = ''
            self.station_type = ''

    def jumped_since(self, since: datetime | None, carrier_id=None) -> dict | None:
        """ Jump/location event of the carrier at or after 'since'. Events of another carrier are ignored. """
        lj = self.last_jump
        if not lj:
            return None
        if since is not None and (lj['time'] is None or lj['time'] < since):
            return None
        if carrier_id is not None and lj.get('carrier_id') not in (None, carrier_id):
            return None
        return lj

    def pending_request(self, now: datetime | None = None) -> dict | None:
        """ The last jump request if it is not cancelled and the jump has not happened yet. """
        r = self.request
        if not r or self.cancelled_at is not None:
            return None
        if r['time'] and self.jumped_since(r['time'], r.get('carrier_id')):
            return None
        now = now or datetime.now(timezone.utc)
        if r['departure'] and r['departure'] < now - timedelta(minutes=10):
            return None  # old request, the jump event was not seen (not on board)
        return r

    @property
    def location(self) -> str:
        """ Star system the carrier is in (last CarrierJump / CarrierLocation / docked at it), '' if unknown. """
        return self.location_by_id.get(self.carrier_id, '') if self.carrier_id is not None else ''

    def carrier_summary(self) -> dict:
        s = self.stats or {}
        space = s.get('SpaceUsage', {}) or {}
        fin = s.get('Finance', {}) or {}
        fi = self.fuel_info()
        return {'name': s.get('Name', ''), 'callsign': s.get('Callsign', ''), 'fuel': fi['fuel'],
                'fuel_estimated': fi['estimated'], 'fuel_per_jump': fi['per_jump'], 'fuel_reported': fi['reported'],
                'type': {'SquadronCarrier': 'squadron', 'FleetCarrier': 'personal'}.get(self.carrier_type, ''),
                'balance': fin.get('CarrierBalance'), 'free_space': space.get('FreeSpace'),
                'capacity': space.get('TotalCapacity'), 'docking': s.get('DockingAccess', '')}


# ----------------------------------------------------------------------------------------------------------------------
# Discord
# ----------------------------------------------------------------------------------------------------------------------
class DiscordNotifier:
    """ Discord webhook with an embed per message; in single message mode the last message is edited. """

    def __init__(self, url: str, single_message: bool = False, image: str = ''):
        self.url = (url or '').strip()
        self.single = single_message
        self.image = (image or '').strip()
        self._msg_id = None
        self._embed = None

    @property
    def enabled(self) -> bool:
        return self.url.startswith('https://')

    @staticmethod
    def stage_list(names: list[str], current: int) -> str:
        out = []
        for i, n in enumerate(names):
            if i < current:
                out.append(f"~~{n}~~")
            elif i == current:
                out.append(f"**{n}...**" if i < len(names) - 1 else f"**{n}**")
            else:
                out.append(n)
        return "\n".join(out)

    def post(self, title: str, route_name: str, lines: list[str], stage: int | None = None) -> bool:
        if not self.enabled:
            return False
        embed = {'title': title, 'description': "\n".join(lines), 'author': {'name': route_name},
                 'footer': {'text': 'EDAP Fleet Carrier Autojump'}, 'color': 0xF07B05}
        if self.image:
            embed['image'] = {'url': self.image}
        if stage is not None:
            embed['fields'] = [{'name': 'Jump stage', 'value': self.stage_list(JUMP_STAGES, stage)}]
        self._embed = embed
        if self.single and self._msg_id:
            return self._send(edit=True)
        return self._send(edit=False)

    def update_stage(self, stage: int) -> bool:
        if not self.enabled or not self._embed or not self._msg_id:
            return False
        self._embed['fields'] = [{'name': 'Jump stage', 'value': self.stage_list(JUMP_STAGES, stage)}]
        if stage >= len(JUMP_STAGES) - 1:
            self._embed['description'] = re.sub(r"<t:\d+:R>", "countdown expired", self._embed['description'])
        return self._send(edit=True)

    def _send(self, edit: bool) -> bool:
        import requests
        try:
            if edit:
                r = requests.patch(f"{self.url}/messages/{self._msg_id}", json={'embeds': [self._embed]}, timeout=15)
            else:
                r = requests.post(self.url, params={'wait': 'true'}, json={'embeds': [self._embed]}, timeout=15)
            if r.status_code == 429:
                sleep(min(10.0, float(r.json().get('retry_after', 2))))
                return self._send(edit)
            r.raise_for_status()
            if not edit:
                self._msg_id = r.json().get('id')
            return True
        except Exception as e:
            if is_interrupt(e):
                raise
            logger.warning(f"Discord webhook failed: {e}")
            return False


def discord_time(dt: datetime, style: str = 'R') -> str:
    """ Discord time stamp (shown in the reader's time zone, 'R' = relative countdown). """
    return f"<t:{int(dt.timestamp())}:{style}>"


# ----------------------------------------------------------------------------------------------------------------------
# Positions (mouse) in the carrier galaxy map
# ----------------------------------------------------------------------------------------------------------------------
def norm_text(s: str) -> str:
    """ Upper case letters and digits only (OCR drops or adds '-' and blanks: 'AQ-E C25-632' / 'AQE C25632'). """
    return re.sub(r'[^A-Z0-9]', '', str(s).upper())


def fuzzy_contains(text: str, want: str, min_ratio: float = 0.8) -> bool:
    """ 'want' is in 'text' allowing OCR errors (both normalised). 'SETCARGIERDESTINATION' contains
    'CARRIERDESTINATION' (OCR of the recording). """
    from difflib import SequenceMatcher
    if not want or not text:
        return False
    if want in text:
        return True
    n = len(want)
    if len(text) < n * min_ratio:
        return False
    best = 0.0
    for i in range(0, max(1, len(text) - n + 1)):
        best = max(best, SequenceMatcher(None, text[i:i + n], want).ratio())
    return best >= min_ratio


def merge_lines(ocr_items: list, max_gap: float = 1.5) -> list[tuple[str, tuple]]:
    """ OCR items merged into text lines: OCR reads 'SYSTEM' + 'INFORMATION' or 'IOWHAIRLD' + 'AQ-EC25-632' (the
    right piece 0.5 px higher, overlapping) as separate items. Returns [(normalised text, (x1, y1, x2, y2))].
    Pieces are joined when on one line and the gap is below max_gap text heights. """
    lines = []
    for it in sorted(ocr_items, key=lambda it: (it[1][1] + it[1][3]) / 2):
        yc, h = (it[1][1] + it[1][3]) / 2, max(1.0, it[1][3] - it[1][1])
        if lines and abs(lines[-1][0] - yc) < 0.5 * h:
            lines[-1][1].append(it)
        else:
            lines.append([yc, [it]])
    out = []
    for _yc, its in lines:
        cur = None
        for t, (x1, y1, x2, y2) in sorted(its, key=lambda it: it[1][0]):
            h = max(1.0, y2 - y1)
            if cur is not None and -h <= x1 - cur[1][2] < max_gap * h:
                cur = (cur[0] + norm_text(t), (cur[1][0], min(cur[1][1], y1), max(cur[1][2], x2), max(cur[1][3], y2)))
                out[-1] = cur
            else:
                cur = (norm_text(t), (x1, y1, x2, y2))
                out.append(cur)
    return out


def _panel_heading(ocr_items: list):
    """ Box of the heading SYSTEM INFORMATION, or None. """
    for t, b in merge_lines(ocr_items):
        if 'SYSTEMINFORMATION' in t or fuzzy_contains(t, 'SYSTEMINFORMATION'):
            return b
    return None


def find_jump_button(ocr_items: list, button_text: str = "CARRIER DESTINATION"):
    """ Screen position of the SET CARRIER DESTINATION button from OCR items [(text, (x1, y1, x2, y2))].
    The panel shows the text twice: the line under 'DESTINATION INFORMATION' and the yellow button below it.
    The lowest one is the button. If OCR only read the line, the button is below it (layout of the panel in the
    recording: info heading y 255, line 287, button 342 -> button = line + 1.7 x (line - heading)). """
    want = norm_text(button_text or "CARRIER DESTINATION")
    head = _panel_heading(ocr_items)
    if head is not None:  # only the panel (map labels left of it are dropped)
        ocr_items = [it for it in ocr_items if it[1][0] >= head[0] - (head[3] - head[1])]
    ocr_items = merge_lines(ocr_items)
    hits = [b for t, b in ocr_items if fuzzy_contains(t, want)]
    if not hits:
        return None
    hits.sort(key=lambda b: (b[1] + b[3]) / 2)
    x1, y1, x2, y2 = hits[-1]
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    if len(hits) == 1:
        # heading 'DESTINATION INFORMATION' (OCR may split it into two pieces)
        heads = [b for t, b in ocr_items if 'INFORMATION' in norm_text(t) and 'SYSTEM' not in norm_text(t)]
        if heads:
            hy = (heads[0][1] + heads[0][3]) / 2
            if 0 < cy - hy < 3 * max(1.0, y2 - y1):
                cy = cy + 1.7 * (cy - hy)  # only the line was read: the button is below it
    return int(cx), int(cy)


# ----------------------------------------------------------------------------------------------------------------------
# Screen checks (measured on the recordings of 12/12/2026: video frames scaled back to the game at 3440x1440)
# ----------------------------------------------------------------------------------------------------------------------
# Regions in game pixels at 3440x1440. Elite scales its UI with the screen height and centres it: x is taken
# relative to the screen centre (see ref_rect).
UI_REGIONS = {
    'dock_menu': (1350, 860, 2100, 1320),   # docking menu: CARRIER SERVICES 1604-1834/1110-1142, AUTO LAUNCH, ...
    'tiles': (620, 560, 2000, 1140),        # station services tiles: CARRIER MANAGEMENT 1618-1926/1066-1092
    'mgmt_title': (1300, 15, 2150, 95),     # 'SQUADRON CARRIER | MANAGEMENT' 1440-1996/32-70
    'mgmt_label': (540, 180, 1000, 700),    # label of the selected icon: SUMMARY 606/232, NAVIGATION 604/310
    'nav_button': (600, 1060, 1200, 1230),  # 'OPEN GALAXY MAP' 802-1052/1160-1186 (orange when selected)
    'map_title': (1300, 20, 2150, 90),      # 'SQUADRON CARRIER MODE | SET DESTINATION' 1368-2068/38-68
    # refuel (recording 12/12/2026 19:04, Panther Clipper Mk II: the right panel is part of the cockpit)
    'rpanel': (1150, 250, 2850, 620),       # right panel: tab INVENTORY 1956-2116/324-364, TRANSFER 2422-2582/402-442
    'transfer_list': (1150, 280, 2850, 980),     # TRANSFER ALL TO SHIP 2146-2450/554-592, row TRITIUM 1862-1972/596-632
    'transfer_buttons': (1150, 960, 2450, 1180),  # CANCEL 1244-1340/1008-1048, CONFIRM ITEMS TRANSFER 1416-1744/1024-1090
    'depot': (1150, 680, 2300, 1240),       # TRITIUM DEPOT window: DONATE TRITIUM 1602-1822/1146-1174, then
                                            # 'DONATE TRITIUM' title, 701/701 UNITS, CONFIRM DEPOSIT 1594-1830/1104-1130,
                                            # CANCEL 1660-1764/1160-1190 (selected first)
}
DEPOT_MAX = 1000  # tritium depot of a fleet / squadron carrier
LIT = 0.5  # share of bright pixels around a text: selected 0.77-0.92, not selected 0.0-0.18 (recordings)


def ref_rect(name: str, width: int, height: int) -> tuple[int, int, int, int]:
    """ Region UI_REGIONS[name] in pixels of a width x height Elite window. """
    x1, y1, x2, y2 = UI_REGIONS[name]
    s = height / 1440.0
    cx = width / 2.0
    out = (cx + (x1 - 1720) * s, y1 * s, cx + (x2 - 1720) * s, y2 * s)
    return (int(max(0, out[0])), int(max(0, out[1])), int(min(width, out[2])), int(min(height, out[3])))


def lit_fraction(img) -> float:
    """ Share of bright pixels (brightest channel > 150) in a BGR image. A selected menu entry / tile / button has a
    bright orange, white or yellow background, a not selected one only its text strokes. """
    if img is None or getattr(img, 'size', 0) == 0:
        return 0.0
    import numpy as np
    return float((np.asarray(img)[..., :3].max(axis=-1) > 150).mean())


def tile_key(cur: tuple, target: tuple) -> str | None:
    """ Key that moves the selection from tile 'cur' towards tile 'target' (label boxes): sideways first, then up /
    down - the way of the recording (UNIVERSAL CARTOGRAPHICS -> right SHIPYARD -> right SQUADRON BANK -> down
    CARRIER MANAGEMENT). None when it is the same tile. """
    cx, cy = (cur[0] + cur[2]) / 2, (cur[1] + cur[3]) / 2
    tx, ty = (target[0] + target[2]) / 2, (target[1] + target[3]) / 2
    w = max(1.0, target[2] - target[0])
    h = max(1.0, target[3] - target[1])
    if abs(tx - cx) > 0.4 * w:
        return 'UI_Right' if tx > cx else 'UI_Left'
    if abs(ty - cy) > 2 * h:
        return 'UI_Down' if ty > cy else 'UI_Up'
    return None


class CarrierStepError(RuntimeError):
    """ A screen check failed: nothing more is pressed, EDAP goes back to the docking menu. """


def load_positions(path: str = POSITIONS_FILE) -> dict:
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def save_position(width: int, height: int, name: str, x: int, y: int, path: str = POSITIONS_FILE):
    data = load_positions(path)
    data.setdefault(f"{width}x{height}", {})[name] = [int(x), int(y)]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)


def position_for(name: str, width: int, height: int, path: str = POSITIONS_FILE) -> tuple[int, int]:
    """ Pixel position (relative to the Elite window) of 'search', 'suggestion' or 'jump'. Own calibration first,
    then the CATS table for the resolution, else scaled from the table entry with the closest aspect ratio. """
    key = f"{width}x{height}"
    own = load_positions(path).get(key, {})
    if name in own:
        return int(own[name][0]), int(own[name][1])
    if key in DEFAULT_POSITIONS:
        x, y = DEFAULT_POSITIONS[key][name]
        return int(x), int(y)
    aspect = width / max(1, height)

    def ratio(k):
        w, h = (int(v) for v in k.split('x'))
        return abs(w / h - aspect)

    best = min(DEFAULT_POSITIONS, key=ratio)
    bw, bh = (int(v) for v in best.split('x'))
    x, y = DEFAULT_POSITIONS[best][name]
    return int(round(x * width / bw)), int(round(y * height / bh))


# ----------------------------------------------------------------------------------------------------------------------
# The assist
# ----------------------------------------------------------------------------------------------------------------------
class CarrierAutojump:
    """ Runs in EDAP's engine thread (Fleet Carrier Autojump mode). """

    def __init__(self, ap, route: CarrierRoute, cb=None):
        self.ap = ap
        self.cfg = ap.config
        self.route = route
        self.cb = cb or ap.ap_ckb
        jdir = os.path.dirname(ap.jn.current_log) if getattr(ap.jn, 'current_log', None) else ''
        if not jdir:
            from WindowsKnownPaths import get_path, FOLDERID, UserHandle
            jdir = get_path(FOLDERID.SavedGames, UserHandle.current) + r"\Frontier Developments\Elite Dangerous"
        self.journal = CarrierJournal(jdir)
        self.journal.route_fuel = {str(x['name']).upper(): x['fuel'] for x in route.systems if x.get('fuel')}
        self.journal.route_distance = {str(x['name']).upper(): x['distance'] for x in route.systems
                                       if x.get('distance')}
        self.player = SequencePlayer(ap.keys, bool(self.cfg.get('EnableRandomness', False)))
        self.discord = DiscordNotifier(self.cfg.get('CarrierDiscordWebhook', ''),
                                       bool(self.cfg.get('CarrierDiscordSingleMessage', False)),
                                       self.cfg.get('CarrierDiscordImage', ''))
        self.status = {}  # shown in the Carrier tab
        self._warned_low = False

    # --- helpers
    def c(self, key):
        return self.cfg.get(key, CARRIER_DEFAULTS[key])

    @property
    def squadron(self) -> bool:
        """ Squadron carrier: by the setting, or detected in the journal (CarrierType 'SquadronCarrier'). The menus
        differ (squadron versions of the key sequences). """
        return self.c('CarrierRefuelMode') == 'Squadron' or self.journal.carrier_type == 'SquadronCarrier'

    def refuel_mode(self) -> str:
        return 'Squadron' if self.squadron else self.c('CarrierRefuelMode')

    def log(self, msg: str, voice: bool = False):
        self.cb('log+vce' if voice else 'log', msg)

    def set_status(self, activity: str, **kw):
        self.status.update(kw)
        self.status['activity'] = activity
        self.ap.update_ap_status(f"Carrier: {activity}")

    def route_name(self) -> str:
        return f"Carrier route to {self.route.destination}"

    def wait(self, secs: float, step: float = 1.0):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            sleep(min(step, max(0.0, end - time.monotonic())))
            self.journal.poll()
            self._check_tritium()

    def _check_tritium(self):
        fuel = self.journal.fuel
        if fuel is None:
            return
        low = int(self.c('CarrierLowTritium'))
        if fuel < low and not self._warned_low:
            self._warned_low = True
            self.log(f"Carrier tritium is low: {fuel} t in the depot.", voice=True)
        elif fuel >= low:
            self._warned_low = False

    # --- main
    # --- never stop: supervisor + watchdog -------------------------------------------------------------------------
    _retrying = False
    _busy = None  # [what, since] while a step in the game runs (watched by the watchdog)

    def run(self):
        """ Runs the route and never gives up on an error: only the commander's STOP (EDAP_Interrupt) and the end of
        the route end the carrier mode. A step in the game without progress for CarrierHangTimeout s (watchdog),
        any error (plot failed 3x, way back failed, ...) -> all the way back to the docking menu, new attempt.
        Game gone (connection lost, main menu, closed) -> wait for it / reconnect, new attempt. Not docked -> wait. """
        self._thread = threading.current_thread()
        self._wd_stop = threading.Event()
        wd = threading.Thread(target=self._watchdog, name='CarrierWatchdog', daemon=True)
        wd.start()
        fails = 0
        last_post = 0.0
        last_dock_note = 0.0
        try:
            while True:
                try:
                    res = self._run_route()
                    if res in ('done', 'empty'):
                        return
                    # not docked: wait and look again (the commander may dock meanwhile)
                    self._retrying = True
                    if time.monotonic() - last_dock_note > 600:
                        last_dock_note = time.monotonic()
                        self.log("Carrier: waiting until you are docked at the carrier (checked every minute).")
                    self.set_status("waiting until docked at the carrier")
                    self.wait(60)
                    continue
                except BaseException as e:
                    names = _exc_names(e)
                    if 'EDAP_GameNotRunning' in names:
                        self._busy = None
                        self._wait_for_game()
                    elif 'EDAP_Interrupt' in names and 'EDAP_Interdicted' not in names:
                        raise  # STOP by the commander
                    elif 'CarrierHang' in names or isinstance(e, Exception):
                        self._busy = None
                        fails += 1
                        if 'CarrierHang' in names:
                            what = getattr(self, '_hang_what', '') or 'a step in the game'
                            msg = (f"no progress for {int(float(self.c('CarrierHangTimeout')) / 60)} min in "
                                   f"'{what}'")
                        else:
                            logger.exception("carrier autojump error")
                            msg = str(e) or type(e).__name__
                        self.log(f"Carrier: {msg} - going all the way back to the docking menu, new attempt in "
                                 f"30 s (the carrier mode does not stop).", voice=True)
                        if time.monotonic() - last_post > 1800:  # Discord at most every 30 min
                            last_post = time.monotonic()
                            self.discord.post("Flight computer problem", self.route_name(),
                                              [f"{msg}.", "Going back and trying again - the autojump goes on."])
                        self._safe_recover('carrier_hang' if 'CarrierHang' in names else 'carrier_error')
                        self._retry_pause(30)
                    else:
                        raise  # SystemExit / KeyboardInterrupt
                    self._retrying = True
        finally:
            self._wd_stop.set()
            self._busy = None

    def _retry_pause(self, secs: float):
        """ Wait before the next attempt; a hang / error inside the wait itself is ignored (never stop). """
        try:
            self.set_status(f"new attempt in {int(secs)} s")
            self.wait(secs)
        except BaseException as e:
            names = _exc_names(e)
            if 'EDAP_Interrupt' in names and 'EDAP_Interdicted' not in names and 'EDAP_GameNotRunning' not in names:
                raise
            logger.warning(f"carrier retry pause: {e!r}")

    class _InGame:
        def __init__(self, owner, what):
            self.owner, self.what = owner, what

        def __enter__(self):
            self.prev = self.owner._busy
            self.owner._busy = [self.what, time.monotonic(), 0.0]

        def __exit__(self, *a):
            self.owner._busy = self.prev
            return False

    def _in_game(self, what: str):
        """ with self._in_game('plotting ...'): a step in the game, watched by the watchdog. """
        return CarrierAutojump._InGame(self, what)

    def _watchdog(self):
        """ Background thread: a step in the game that runs longer than CarrierHangTimeout raises CarrierHang in the
        engine thread (again every 60 s while it is still stuck). """
        while not self._wd_stop.wait(2.0):
            b = self._busy
            if not b:
                continue
            now = time.monotonic()
            if now - b[1] >= float(self.c('CarrierHangTimeout')) and now - b[2] >= 60:
                b[2] = now
                self._hang_what = b[0]
                logger.warning(f"carrier watchdog: no progress for {now - b[1]:.0f} s in '{b[0]}' - interrupting")
                async_raise(self._thread, CarrierHang)

    def _safe_recover(self, shot: str):
        """ All the way back to the docking menu: checked first, then blind (back / panel key) until the cockpit.
        Never raises (except the commander's STOP). """
        from EDAP_data import GuiFocusInternalPanel, GuiFocusNoFocus
        try:
            self._save_debug_screenshot(shot)
            try:
                self.ap._release_keys_safe()
            except Exception as e:
                if is_interrupt(e) and 'CarrierHang' not in _exc_names(e):
                    raise
            with self._in_game('going back to the docking menu'):
                from Screen import set_focus_elite_window
                set_focus_elite_window()
                sleep(0.5)
                try:
                    self._back_to_dock_menu(max_presses=8)
                    return
                except CarrierStepError as e:
                    logger.warning(f"carrier recover: {e} - going back without checks")
                for _ in range(12):
                    f = self._focus()
                    if f == GuiFocusNoFocus:
                        break
                    if f == GuiFocusInternalPanel:
                        self.player.press('4')
                    else:
                        self._key('UI_Back')
                    sleep(1.5)
                self.log(f"Carrier: back in the cockpit (GuiFocus {self._focus()}).")
        except BaseException as e:
            names = _exc_names(e)
            if 'EDAP_Interrupt' in names and 'EDAP_Interdicted' not in names and 'EDAP_GameNotRunning' not in names:
                raise
            logger.warning(f"carrier recover: {e!r}")

    def _wait_for_game(self):
        """ Game not playable: wait for it / reconnect (Waypoint fail-safe), then the route goes on. """
        self.set_status("waiting for the game")
        self.log("Carrier: the game is not playable - waiting for it, then the autojump goes on.", voice=True)
        try:
            from EDRecovery import WaypointRecovery
            WaypointRecovery(self.ap).wait_for_game()
        except BaseException as e:
            names = _exc_names(e)
            if 'EDAP_Interrupt' in names and 'EDAP_GameNotRunning' not in names and 'EDAP_Interdicted' not in names:
                raise
            logger.warning(f"carrier wait for game: {e!r}")
            self._retry_pause(60)

    def _run_route(self) -> str:
        """ One pass through the route. Returns 'done' (route complete / nothing left), 'empty' (no route) or
        'not_docked'. Errors and hangs are handled by run(). """
        if not self.route.systems:
            self.log("Fleet Carrier Autojump: the route is empty (Carrier tab).")
            return 'empty'
        if self.route.index >= len(self.route.systems):
            self.log("Fleet Carrier Autojump: the route is already complete. Set the start system in the Carrier tab.")
            return 'empty'
        ensure_default_sequences()
        self.journal.prime()
        self.journal.poll()
        if not self._skip_reached():
            return 'done'
        start_index = self.route.index
        resumed = start_index > 0
        self.log(f"Fleet Carrier Autojump: {self.route.remaining()} jump(s) to {self.route.destination}, starting with "
                 f"{self.route.systems[start_index]['name']}.", voice=not self._retrying)
        s = self.journal.carrier_summary()
        if s['name']:
            self.log(f"Carrier: {s['name']} ({s['callsign']}), {s['type'] or 'type unknown'} carrier, tritium "
                     f"{s['fuel']} t.")
        need = self.route.tritium_needed()
        if need is not None and self.journal.fuel is not None:
            self.log(f"Tritium for the rest of the route: {need} t, in the depot: {self.journal.fuel} t "
                     f"(refuel after each jump {'on' if self.c('CarrierRefuel') else 'off'}).")
        from EDAP_data import FlagsDocked
        if self.c('CarrierAutoPlot') and not self.ap.status.get_flag(FlagsDocked):
            self.log("Fleet Carrier Autojump: you are not docked. Dock at your carrier and select 'Carrier Services' "
                     "in the docking menu before starting.", voice=not self._retrying)
            return 'not_docked'

        first = True
        while self.route.index < len(self.route.systems):
            target = self.route.systems[self.route.index]['name']
            n_left = self.route.remaining()
            self.set_status(f"jump to {target}", target=target, jumps_left=n_left)
            self.log(f"Carrier: next stop {target} ({n_left} jump(s) left).")

            request = self.plot_jump(target)
            departure = request['departure'] or datetime.now(timezone.utc) + timedelta(seconds=900)
            eta = self.route.eta(float(self.c('CarrierJumpInterval')), departure)
            self.status.update(departure=departure, eta=eta)
            secs = (departure - datetime.now(timezone.utc)).total_seconds()
            self.log(f"Carrier jump to {target} locked in, departure in {timedelta(seconds=int(max(0, secs)))}"
                     f"{', ETA ' + eta.astimezone().strftime('%a %H:%M') if eta else ''}.", voice=first)

            lines = []
            if first and not resumed:
                title = "Flight begun"
                lines += ["The flight computer has begun navigating the carrier.", "Route:",
                          "\n".join(self.route.names[self.route.index:])]
            elif first:
                title = "Flight resumed"
                lines.append("The flight computer has resumed navigation.")
            else:
                title = "Carrier jump"
                prev = self.route.systems[self.route.index - 1]['name']
                lines.append(f"Jump to {prev} successful.")
            lines += [f"The carrier is now jumping to **{target}**.", f"Jumps remaining: {n_left}",
                      f"Departure: {discord_time(departure)}"]
            if eta:
                lines.append(f"Estimated arrival at {self.route.destination}: {discord_time(eta, 'f')} "
                             f"({discord_time(eta)})")
            self.discord.post(title, self.route_name(), lines, stage=0)
            first = False

            self.wait_for_jump(target, departure)

            # jump done: save the progress (a stop now resumes with the next system)
            self.route.index += 1
            self.route.save()
            self.status['jumps_left'] = self.route.remaining()
            last = self.route.index >= len(self.route.systems)
            self.log(f"Carrier arrived in {target}.", voice=last)

            if not last:
                if self.c('CarrierRefuel') and self.c('CarrierAutoPlot'):
                    t_refuel = departure + timedelta(seconds=float(self.c('CarrierRefuelDelay')))
                    self._wait_until(t_refuel, "waiting for the carrier services")
                    if not self.refuel():
                        # a check failed (wrong screen, slow window): one new attempt, there is time until the plot
                        self.log("Carrier: refuel - new attempt in 20 s.")
                        self.wait(20)
                        self.refuel()
                t_next = departure + timedelta(seconds=float(self.c('CarrierCooldown')))
                self._wait_until(t_next, "FSD cooling down")
                self.discord.update_stage(len(JUMP_STAGES) - 1)

        self.discord.update_stage(len(JUMP_STAGES) - 1)
        self.discord.post("Carrier arrived", self.route_name(),
                          [f"The route is complete, the carrier has arrived at **{self.route.destination}**.", "o7"])
        self.set_status("route complete", target='', jumps_left=0)
        self.log(f"Fleet Carrier route complete: arrived at {self.route.destination}.", voice=True)
        return 'done'

    def _wait_until(self, when: datetime, activity: str):
        while True:
            left = (when - datetime.now(timezone.utc)).total_seconds()
            if left <= 0:
                return
            self.set_status(f"{activity} ({timedelta(seconds=int(left))})")
            self.wait(min(10.0, left))

    # --- jump
    def _skip_reached(self) -> bool:
        """ The carrier is already in a system of the route (e.g. jumped by hand or by CATS): continue after it.
        Log 2026-12-12 13:16: the route started at Iowhairld AQ-E c25-632 while the carrier was already one jump
        further in Iowhairld NA-Y c14-1059 - that would have been a jump back. Returns False if nothing is left. """
        here = self.journal.location
        if not here:
            return True
        names = [n.upper() for n in self.route.names]
        idx = next((i for i in range(len(names) - 1, self.route.index - 1, -1) if names[i] == here.upper()), None)
        if idx is None:
            return True
        self.route.index = idx + 1
        self.route.save()
        if self.route.index >= len(self.route.systems):
            self.log(f"Fleet Carrier Autojump: the carrier is already in {here}, the end of the route.", voice=True)
            return False
        self.log(f"Carrier is already in {here} (route system {idx + 1}): the route continues with "
                 f"{self.route.systems[self.route.index]['name']}.")
        return True

    def plot_jump(self, target: str) -> dict:
        """ Plots the jump (or waits for the commander to plot it). Returns the confirmed CarrierJumpRequest. """
        self.journal.poll()
        pend = self.journal.pending_request()
        if pend and pend['system'].upper() == target.upper():
            self.log(f"Carrier jump to {target} is already set.")
            return pend

        if not self.c('CarrierAutoPlot'):
            try:
                import pyperclip
                pyperclip.copy(target.lower())
            except Exception as e:
                logger.debug(f"clipboard: {e}")
            self.log(f"Please plot the carrier jump to {target}. The name is on the clipboard.", voice=True)
            self.set_status(f"waiting for you to plot the jump to {target}")
            while True:
                self.wait(2)
                pend = self.journal.pending_request()
                if pend and pend['system'].upper() == target.upper():
                    return pend

        retries = int(self.c('CarrierPlotRetries'))
        for attempt in range(1, retries + 1):
            self.set_status(f"plotting the jump to {target} (attempt {attempt})")
            from Screen import set_focus_elite_window
            set_focus_elite_window()
            sleep(0.5)
            req_before = self.journal.request

            def current_request():
                self.journal.poll()
                return self.journal.request

            def confirmed() -> bool:
                r = current_request()
                return r is not None and r is not req_before and r['system'].upper() == target.upper()

            guard = self._in_game(f"plotting the jump to {target}")
            guard.__enter__()
            try:
                self._plot_in_game(target, confirmed, current_request)
            except Exception as e:
                if is_interrupt(e):
                    raise
                if isinstance(e, CarrierStepError):
                    logger.warning(f"carrier plot: {e}")
                else:
                    logger.exception("carrier plot failed")
                self.log(f"Carrier: stopped before a wrong key - {e}")
            # confirmation by the journal
            t_end = time.monotonic() + float(self.c('CarrierConfirmTimeout'))
            while time.monotonic() < t_end:
                if confirmed():
                    # the game goes back to carrier management by itself; back to the docking menu, checked
                    # ('Carrier Services' stays selected for the refuel and the next jump)
                    req = self.journal.request
                    sleep(2.0)
                    try:
                        self._back_to_dock_menu()
                    except Exception as e:
                        if is_interrupt(e):
                            raise
                        self.log(f"Carrier: jump set, but the way back to the docking menu failed ({e}).")
                    guard.__exit__()
                    return req
                sleep(0.5)
            r = self.journal.request
            got = r['system'] if (r is not None and r is not req_before) else 'nothing'
            self.log(f"Carrier jump to {target} not confirmed by the journal (got: {got}). Retrying.")
            self._save_debug_screenshot('carrier_plot_failed')
            try:
                self._back_to_dock_menu()  # checked, instead of the blind CATS sequence jump_fail
            except Exception as e:
                if is_interrupt(e):
                    raise
                self.log(f"Carrier: could not get back to the docking menu ({e}) - going back without checks.")
                raise
            finally:
                guard.__exit__()
            self.wait(2)
        raise RuntimeError(f"could not plot the carrier jump to {target} after {retries} attempts")

    def _plot_in_game(self, target: str, confirmed=None, current_request=None):
        """ Sets the carrier destination the way of the recording of 12/12/2026 01:27 UTC (video
        '2026-12-12 02-27-23.mp4', jump request to Iowhairld AQ-E c25-632 after 24 s). Every key of the menus is
        only pressed after a screen check shows the right thing selected (the blind CATS key sequences pressed wrong
        buttons again and again):
          1 docking menu: CARRIER SERVICES selected -> select
          2 station services: selection moved to the tile CARRIER MANAGEMENT -> select
          3 carrier management: the selected icon is NAVIGATION -> select
          4 navigation panel: OPEN GALAXY MAP selected -> select
          5 galaxy map in carrier mode ('... CARRIER MODE | SET DESTINATION')
          6 search: type the name, suggestion no. N, select (the map flies to the system)
          7 mouse on SET CARRIER DESTINATION, the button lights up -> click
        The system search is not read by OCR (it read names wrong and stopped good plots): like the ship's route
        (EDGalaxyMap, check of NavRoute.json) the journal tells the system - the CarrierJumpRequest. A request to
        another system: back to the docking menu and the next suggestion. A failed screen check raises
        CarrierStepError (debug screenshot, nothing more pressed). """
        for result_no in range(1, 4):
            if result_no > 1:
                self._back_to_dock_menu()
            before = current_request() if current_request is not None else None
            self._open_carrier_map()
            self._search_and_select(target, result_no)
            self._click_jump_button(None, confirmed)
            if current_request is None:
                return
            r = self._wait_new_request(current_request, before, float(self.c('CarrierConfirmTimeout')))
            if r is None or r['system'].upper() == target.upper():
                return  # nothing: plot_jump goes back and tries again; the target: done
            self.log(f"Carrier: search suggestion {result_no} set the jump to {r['system']}, not {target} - "
                     f"next suggestion.", voice=True)
            self._save_debug_screenshot('carrier_wrong_system')
        self._fail('search', f"no search suggestion set the jump to {target} (3 suggestions)")

    @staticmethod
    def _wait_new_request(current_request, before, secs: float):
        """ The jump request newer than 'before' from the journal, or None after 'secs'. """
        t_end = time.monotonic() + secs
        while True:
            r = current_request()
            if r is not None and r is not before:
                return r
            if time.monotonic() >= t_end:
                return None
            sleep(0.5)

    # --- checked steps ------------------------------------------------------------------------------------------------
    def _fail(self, step: str, msg: str):
        self._save_debug_screenshot(f'carrier_check_{step}')
        raise CarrierStepError(f"check '{step}' failed: {msg}")

    def _step(self, no, text: str, what: str = 'plot', total: int | None = 7):
        n = f"{no}/{total}" if total else f"{no}"
        self.set_status(f"{what} step {n}: {text}")
        logger.info(f"carrier {what} step {n}: {text}")

    def _region(self, name: str) -> list[float]:
        left, top, width, height = self._window()
        x1, y1, x2, y2 = ref_rect(name, width, height)
        return [x1 / width, y1 / height, x2 / width, y2 / height]

    def _lines(self, region: str, name: str, scale: float | None = 1.0, merge: bool = True) -> list[tuple[str, tuple]]:
        res = self._ocr(self._region(region), name, scale)
        if not res:
            return []
        return merge_lines(res) if merge else res

    @staticmethod
    def _find(lines: list, text: str, min_ratio: float = 0.8):
        """ Box of the line that contains 'text' (OCR errors allowed), or None. """
        want = norm_text(text)
        for t, b in lines:
            if fuzzy_contains(t, want, min_ratio):
                return b
        return None

    def _lit(self, box, pad: float = 0.35) -> float:
        """ Bright share around a text box (screen pixels): >= LIT means selected. """
        try:
            scr = self.ap.scr
            x1, y1, x2, y2 = box
            p = (y2 - y1) * pad
            img = scr.get_screen(max(0, x1 - p - scr.mon['left']), max(0, y1 - p - scr.mon['top']),
                                 x2 + p - scr.mon['left'], y2 + p - scr.mon['top'], rgb=False)
        except Exception as e:
            if is_interrupt(e):
                raise
            logger.debug(f"carrier lit: {e}")
            return 0.0
        return lit_fraction(img)

    def _wait_lines(self, region: str, text: str, timeout: float, scale: float | None = 1.0, merge: bool = True,
                    settle: float = 0.0, min_tries: int = 2) -> list:
        """ OCR the region until 'text' is in it (screens need a moment to load). Returns the lines or [].
        'settle': wait before the first picture (opening animation). At least 'min_tries' pictures even when one OCR
        takes longer than the timeout: in game the OCR of the depot took 13.4 s, the only picture was taken 0.3 s
        after the key - before the window had opened - and the open window with DONATE TRITIUM was never seen
        (12/12-13/12/2026 23:59 and 01:18). """
        if settle > 0:
            sleep(settle)
        t_end = time.monotonic() + timeout
        tries = 0
        while True:
            lines = self._lines(region, f'carrier_{region}', scale, merge)
            tries += 1
            if self._find(lines, text) is not None:
                return lines
            if time.monotonic() >= t_end and tries >= min_tries:
                logger.info(f"carrier: '{text}' not in {region}: {[t for t, _b in lines][:10]}")
                return []
            sleep(0.7)

    def _focus(self) -> int:
        try:
            return int(self.ap.status.get_gui_focus())
        except Exception as e:
            if is_interrupt(e):
                raise
            return -1

    def _key(self, binding: str):
        self.ap.keys.send(binding)

    def _back_to_dock_menu(self, max_presses: int = 6):
        """ UI_Back until the cockpit shows the docking menu with CARRIER SERVICES (checked after every press). """
        from EDAP_data import GuiFocusInternalPanel, GuiFocusNoFocus
        if self._focus() == GuiFocusInternalPanel:  # right panel (refuel): closed with its key like in the recording
            self.player.press('4')
            sleep(1.0)
        for i in range(max_presses + 1):
            if self._focus() == GuiFocusNoFocus:
                if self._wait_lines('dock_menu', 'CARRIER SERVICES', 2.5, scale=0.75):
                    if i:
                        logger.info(f"carrier: back in the docking menu ({i}x back)")
                    return
            if i == max_presses:
                break
            self._key('UI_Back')
            sleep(1.5)
        self._fail('back', "the docking menu with CARRIER SERVICES did not come back")

    def _select_carrier_services(self):
        """ Docking menu: CARRIER SERVICES selected (checked after every key), then UI_Select. """
        lines = self._wait_lines('dock_menu', 'CARRIER SERVICES', 4.0, scale=0.75)
        target = self._find(lines, 'CARRIER SERVICES')
        if target is None:
            self._fail('dock_menu', "no docking menu with CARRIER SERVICES (dock at the carrier, cockpit view)")
        entries = [b for t, b in lines if any(k in t for k in ('CARRIERSERVICES', 'AUTOLAUNCH', 'DISEMBARK'))]
        for _ in range(6):
            if self._lit(target) >= LIT:
                break
            lit = [b for b in entries if self._lit(b) >= LIT]
            # selection below CARRIER SERVICES -> up; nothing selected in the list (icons above) -> down
            self._key('UI_Up' if lit and lit[0][1] > target[1] else 'UI_Down')
            sleep(0.5)
        else:
            self._fail('dock_menu', "CARRIER SERVICES could not be selected")
        self._key('UI_Select')

    def _select_tile(self, name: str):
        """ Station services of the carrier: tile 'name' selected (checked after every key), then UI_Select. """
        from EDAP_data import GuiFocusStationServices
        if not self.ap.status.wait_for_gui_focus(GuiFocusStationServices, timeout=12):
            self._fail('tiles', "the station services of the carrier did not open")
        lines = self._wait_lines('tiles', name, 12.0, scale=0.6)
        target = self._find(lines, name)
        if target is None:
            self._fail('tiles', f"tile {name} not found")
        th = target[3] - target[1]
        tiles = [b for t, b in lines if len(t) >= 5 and (b[3] - b[1]) < 2.5 * th]  # no merged giant boxes
        last = None
        same = 0
        for _ in range(10):
            if self._lit(target) >= LIT:
                break
            lit = [b for b in tiles if self._lit(b) >= LIT]
            if not lit:
                same += 1
                if same > 4:
                    self._fail('tiles', "no tile is selected")
                sleep(0.6)
                continue
            cur = lit[0]
            if last is not None and cur == last:
                same += 1
                if same > 2:
                    self._fail('tiles', "the selection does not move")
            else:
                same = 0
            last = cur
            key = tile_key(cur, target)
            if key is None:
                break
            self._key(key)
            sleep(0.5)
        if self._lit(target) < LIT:
            self._fail('tiles', f"tile {name} could not be selected")
        self._key('UI_Select')

    def _open_carrier_map(self):
        """ Steps 1-5 (see _plot_in_game). """
        from EDAP_data import GuiFocusGalaxyMap, GuiFocusNoFocus, GuiFocusStationServices
        if self._focus() == GuiFocusGalaxyMap and self._map_mode() == 'carrier':
            logger.info("carrier: the carrier galaxy map is already open")
            return
        if self._focus() != GuiFocusNoFocus:
            self._back_to_dock_menu()

        # 1 docking menu: CARRIER SERVICES selected
        self._step(1, "docking menu - CARRIER SERVICES")
        self._select_carrier_services()

        # 2 station services: tile CARRIER MANAGEMENT
        self._step(2, "station services - tile CARRIER MANAGEMENT")
        self._select_tile('CARRIER MANAGEMENT')

        # 3 carrier management: selected icon NAVIGATION
        self._step(3, "carrier management - NAVIGATION")
        if not self._wait_lines('mgmt_title', 'MANAGEMENT', 25.0):
            self._fail('management', "carrier management did not open")
        sleep(0.8)
        for _ in range(10):
            labels = [t for t, _b in self._lines('mgmt_label', 'carrier_mgmt_label')]
            if any(fuzzy_contains(t, 'NAVIGATION', 0.8) for t in labels):
                break
            # first icon SUMMARY -> NAVIGATION is the next one down; any other icon: up towards them
            self._key('UI_Down' if any(fuzzy_contains(t, 'SUMMARY', 0.8) for t in labels) else 'UI_Up')
            sleep(0.6)
        else:
            self._fail('management', "the icon NAVIGATION could not be selected")
        self._key('UI_Select')

        # 4 navigation panel: OPEN GALAXY MAP selected
        self._step(4, "navigation - OPEN GALAXY MAP")
        lines = self._wait_lines('nav_button', 'OPEN GALAXY MAP', 6.0)
        button = self._find(lines, 'OPEN GALAXY MAP')
        if button is None:
            self._fail('navigation', "button OPEN GALAXY MAP not found")
        t_end = time.monotonic() + 3.0
        while self._lit(button) < LIT:
            if time.monotonic() > t_end:
                self._fail('navigation', "OPEN GALAXY MAP is not selected")
            sleep(0.3)
        self._key('UI_Select')

        # 5 galaxy map in carrier mode
        self._step(5, "galaxy map - carrier mode")
        if not self.ap.status.wait_for_gui_focus(GuiFocusGalaxyMap, timeout=12):
            self._fail('map', "the carrier galaxy map did not open")
        sleep(1.5)  # the map needs a moment to accept input
        if self._map_mode() != 'carrier':
            self._fail('map', "the galaxy map is not in carrier mode ('CARRIER MODE | SET DESTINATION')")

    def _search_and_select(self, target: str, result_no: int = 1):
        """ Step 6: the keys of the ship's route (EDGalaxyMap._search_system): UI_Up, UI_Select (search field), type
        the name, wait for the suggestion list, UI_Down x result_no, UI_Select (the map flies to the system and opens
        SYSTEM INFORMATION). No OCR: the journal tells afterwards which system was set. """
        from pyautogui import typewrite
        self._step(6, f"search {target} (suggestion {result_no})")
        self._key('UI_Up')
        sleep(0.2)
        self._key('UI_Select')  # open the search field
        sleep(0.5)
        self.ap.keys.wait_for_focus()
        typewrite(target.upper(), interval=0.15)
        sleep(2.0)  # the suggestion list needs a moment
        for _ in range(result_no):
            self._key('UI_Down')
            sleep(0.3)
        self._key('UI_Select')  # the map flies to the system, the panel opens
        sleep(2.5)

    def _ocr(self, rect: list[float], name: str, scale: float | None = None):
        """ OCR of a screen region (fractions). Returns [(text, (x1, y1, x2, y2) in screen pixels)] or None.
        The image is scaled down to a 720 px screen height first: in game the OCR of the old large regions took
        20-47 s (log 2026-12-12 13:16, the commander thought it never clicks); small region + half size: ~1/6 of
        the time, and OCR reads whole lines ('SYSTEM INFORMATION' instead of 'SYSTEM' + 'INFORMATION'). """
        try:
            import cv2
            scr = self.ap.scr
            sw, sh = scr.screen_width, scr.screen_height
            ox, oy = scr.mon['left'] + rect[0] * sw, scr.mon['top'] + rect[1] * sh
            img = scr.get_screen(rect[0] * sw, rect[1] * sh, rect[2] * sw, rect[3] * sh, rgb=False)
            if img is None:
                return None
            f = min(1.0, 720.0 / max(1, sh)) if scale is None else float(scale)
            if f < 0.99:
                img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
            if img.ndim == 3 and img.shape[2] == 3:
                img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
            t0 = time.monotonic()
            ocr_data, _texts = self.ap.ocr.image_ocr(img, name)
            logger.debug(f"carrier OCR {name}: {img.shape[1]}x{img.shape[0]} px in {time.monotonic() - t0:.1f} s")
        except Exception as e:
            if is_interrupt(e):
                raise
            logger.debug(f"carrier OCR {name}: {e}")
            return None
        if ocr_data is None:
            return None
        out = []
        for res in ocr_data:
            try:
                texts = res['rec_texts']
                boxes = res['rec_boxes'] if 'rec_boxes' in res else None
                polys = res['rec_polys'] if 'rec_polys' in res else None
            except Exception:
                continue
            for i, t in enumerate(texts):
                if boxes is not None and len(boxes) > i:
                    x1, y1, x2, y2 = [float(v) for v in boxes[i]]
                elif polys is not None and len(polys) > i:
                    xs, ys = [float(p[0]) for p in polys[i]], [float(p[1]) for p in polys[i]]
                    x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
                else:
                    continue
                out.append((str(t), (ox + x1 / f, oy + y1 / f, ox + x2 / f, oy + y2 / f)))
        logger.debug(f"carrier OCR {name}: {[t for t, _b in out]}")
        return out

    def _map_mode(self) -> str:
        """ 'carrier', 'ship' or '' (unknown) from the galaxy map title ('SQUADRON CARRIER MODE | SET
        DESTINATION' in carrier mode). """
        # title strip at the top centre (3440x1440: x 1366-2071, y 40-69), full size (small text)
        res = self._ocr(self._region('map_title'), 'carrier_map_title', 1.0)
        if not res:
            return ''
        joined = norm_text(" ".join(t for t, _b in res))
        if 'CARRIERMODE' in joined or fuzzy_contains(joined, 'SETDESTINATION', 0.85):
            return 'carrier'
        # CARTOGRAPHICS is the logo of both maps: 'ship' only without any carrier text
        if ('CARTOGRAPHICS' in joined or 'GALAXYMAP' in joined) and 'CARRIER' not in joined \
                and 'DESTINATION' not in joined:
            return 'ship'
        return ''

    def _jump_button_by_ocr(self):
        """ Position of the SET CARRIER DESTINATION button read by OCR in the SYSTEM INFORMATION panel, or None.
        Only a fallback when the button does not light up at the click position (the system name is not read). """
        if not self.c('CarrierUseOCRButton'):
            return None
        res = self._ocr(self._panel_rect(), 'carrier_panel')
        return find_jump_button(res, self.c('CarrierJumpButtonText')) if res else None

    def _panel_rect(self) -> list[float]:
        """ Screen region (fractions) of the SYSTEM INFORMATION panel, around the click position of the button.
        Recording, 3440x1440: click 2487,511, panel x 2235-2796, heading y 250, button bottom 569. In screen
        heights (the UI scales with the height): x -0.26..+0.30 H, y -0.25..+0.08 H around the click. """
        left, top, width, height = self._window()
        jx, jy = self.jump_click_position()
        jx, jy = jx - left, jy - top
        x1, x2 = max(0.0, jx - 0.26 * height), min(float(width), jx + 0.30 * height)
        y1, y2 = max(0.0, jy - 0.25 * height), min(float(height), jy + 0.08 * height)
        return [x1 / width, y1 / height, x2 / width, y2 / height]

    def jump_click_position(self) -> tuple[int, int]:
        """ Screen position of the click on SET CARRIER DESTINATION: own calibration, else the position of the
        recording (3440x1440: 2487, 511), else scaled from the table. """
        left, top, width, height = self._window()
        x, y = position_for('jump', width, height)
        return left + x, top + y

    def _click_jump_button(self, ocr_pos=None, confirmed=None):
        """ Step 7, the click that starts the carrier jump (keys do not work on this button, only the mouse). As in
        the recording: mouse onto the button, it lights up bright yellow (bright share 0.07 -> 0.91), then the
        click. Only clicked when it lights up under the mouse: first at the click position (recording /
        calibration), else at the button position found by OCR (looked up only then, when not given). Not lit
        anywhere -> no click. """
        self._step(7, "SET CARRIER DESTINATION")
        pos = self.jump_click_position()

        def other(p) -> bool:
            return p is not None and (abs(p[0] - pos[0]) > 40 or abs(p[1] - pos[1]) > 25)

        candidates = [pos]
        looked_up = ocr_pos is not None
        if other(ocr_pos):
            candidates.append(ocr_pos)
        i = 0
        while i < len(candidates):
            p = candidates[i]
            i += 1
            self._hover(p)
            lit = self._button_lit(p)
            if lit < LIT:
                logger.info(f"carrier: button not lit under the mouse at {p} (bright {lit:.2f})")
                if not looked_up:
                    looked_up = True
                    q = self._jump_button_by_ocr()
                    if other(q):
                        candidates.append(q)
                continue
            logger.info(f"carrier: click SET CARRIER DESTINATION at {p} (bright {lit:.2f})")
            self._press_left()
            if confirmed is None or self._wait_confirmed(confirmed, 6.0):
                return
            if self._button_lit(p) >= LIT:  # still there and lit: the click was not taken, once more
                logger.info("carrier: no jump request after the click, clicking once more")
                self._press_left()
                if self._wait_confirmed(confirmed, 6.0):
                    return
            return  # plot_jump checks the journal and goes back if nothing came
        self._fail('button', f"SET CARRIER DESTINATION does not light up under the mouse at {candidates} - "
                             f"no click (set the click position in the Carrier tab)")

    def _button_lit(self, pos) -> float:
        """ Bright share of a small area at the click position (button lit: ~0.9, not lit: ~0.07). """
        left, top, width, height = self._window()
        dx, dy = 0.04 * height, 0.012 * height
        return self._lit((pos[0] - dx, pos[1] - dy, pos[0] + dx, pos[1] + dy), pad=0.0)

    def _hover(self, pos):
        from pynput.mouse import Controller
        ms = Controller()
        self.ap.keys.wait_for_focus()
        x, y = int(pos[0]), int(pos[1])
        ms.position = (x - 12, y - 6)  # come from aside, the game shows the hover state on a mouse move
        sleep(0.15)
        ms.position = (x, y)
        sleep(0.6)  # hover: the button turns bright yellow

    def _press_left(self):
        from pynput.mouse import Button, Controller
        ms = Controller()
        self.ap.keys.wait_for_focus()
        ms.press(Button.left)
        try:
            sleep(0.15)
        finally:
            ms.release(Button.left)

    def _mouse_click(self, pos):
        self._hover(pos)
        self._press_left()

    @staticmethod
    def _wait_confirmed(confirmed, secs: float) -> bool:
        t_end = time.monotonic() + secs
        while time.monotonic() < t_end:
            if confirmed():
                return True
            sleep(0.5)
        return False

    def _window(self) -> tuple[int, int, int, int]:
        from Screen import Screen
        rect = Screen.get_elite_window_rect()
        if rect:
            l, t, r, b = rect
            if r - l > 100 and b - t > 100:
                return l, t, r - l, b - t
        import ctypes
        u = ctypes.windll.user32
        return 0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1)

    def wait_for_jump(self, target: str, departure: datetime):
        """ Countdown until the departure (Discord stages), then wait for the CarrierJump event. Re-plots the
        jump if it was cancelled. """
        stage = 0
        while True:
            self.journal.poll()
            if self.journal.cancelled_at is not None:
                self.log(f"Carrier jump to {target} was cancelled, plotting it again.", voice=True)
                req = self.plot_jump(target)
                departure = req['departure'] or departure
                self.status['departure'] = departure
            left = (departure - datetime.now(timezone.utc)).total_seconds()
            for t, st in JUMP_STAGE_TIMES:
                if left <= t and st > stage:
                    stage = st
                    self.discord.update_stage(stage)
            if left <= 0:
                break
            self.set_status(f"jump to {target} in {timedelta(seconds=int(left))}")
            self.wait(min(5.0, left))

        req = self.journal.request or {}
        timeout = float(self.c('CarrierJumpTimeout'))
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            self.journal.poll()
            lj = self.journal.jumped_since(req.get('time'), req.get('carrier_id'))
            if lj:
                if lj['system'] and lj['system'].upper() != target.upper():
                    self.log(f"Carrier jumped to {lj['system']}, expected {target}.")
                self.discord.update_stage(8)
                return
            if time.monotonic() - t0 > 90 and stage < 7:
                stage = 7
                self.discord.update_stage(stage)
            self.set_status(f"jumping to {target}")
            self.wait(2)
        # No journal event (e.g. not on board): continue after the timeout, like CATS without confirmation
        self.log(f"No 'CarrierJump' journal event for {target} within {timeout:.0f} s after the departure, "
                 f"assuming the jump is done.")
        self.discord.update_stage(8)

    # --- tritium
    def refuel(self):
        """ Checked refuel, the way of the recording of 12/12/2026 19:04 (keys + journal + video):
        A  ship loads tritium from the carrier cargo - only when it carries less than the depot misses:
           A1 right panel (FocusRightPanel) - tab INVENTORY (CycleNextPanel / CyclePreviousPanel)
           A2 button TRANSFER (right)
           A3 transfer screen: row TRITIUM (up from CANCEL)
           A4 hold left: tritium to the ship (1232 t in 2.5 s in the recording) - 'PENDING CHANGES'
           A5 down to CANCEL, right to CONFIRM ITEMS TRANSFER - journal CargoTransfer (tritium, toship)
           A6 panel closed with its key - docking menu
        B  depot: B1 docking menu CARRIER SERVICES, B2 tile TRITIUM DEPOT, B3 DONATE TRITIUM, B4 up from CANCEL to
           CONFIRM DEPOSIT (the amount is preset to what fits: 701/701) - journal CarrierDepositFuel, B5 back.
        Every key only after its screen check. A failed check stops the refuel before the key (debug screenshot),
        goes back to the docking menu and the route goes on. """
        from EDAP_data import GuiFocusNoFocus
        self.journal.poll()
        fuel = self.journal.fuel
        if fuel is not None and fuel >= DEPOT_MAX:
            self.log(f"Carrier: tritium depot full ({fuel} t), no refuel.")
            return True
        missing = DEPOT_MAX - fuel if fuel is not None else None
        ship = self.journal.ship_tritium()
        with self._in_game('refuelling tritium'):
            return self._refuel(fuel, missing, ship)

    def _refuel(self, fuel, missing, ship) -> bool:
        from EDAP_data import GuiFocusNoFocus
        self.set_status("refuelling tritium")
        self.log(f"Carrier: refuelling tritium (depot {fuel if fuel is not None else '?'} t, ship {ship if ship is not None else '?'} t).")
        try:
            if self._focus() != GuiFocusNoFocus:
                self._back_to_dock_menu()
            if ship is None or missing is None or ship < missing:
                self._load_tritium_to_ship()
            else:
                logger.info(f"carrier refuel: the ship carries {ship} t, the depot misses {missing} t - no transfer")
            return self._donate_tritium()
        except CarrierStepError as e:
            self.log(f"Carrier: refuel stopped before a wrong key - {e}. Refuel by hand; the route goes on.",
                     voice=True)
            try:
                self._back_to_dock_menu()
            except CarrierStepError as e2:
                self.log(f"Carrier: {e2} - going back without checks.")
                self._safe_recover('carrier_refuel_back')
            return False

    def _rstep(self, no: str, text: str):
        self._step(no, text, what='refuel', total=None)

    @staticmethod
    def _find_word(lines: list, word: str, min_ratio: float = 0.8):
        """ Box of the line that IS 'word' (TRANSFER, not TRANSFER MODE / TRANSFER ALL TO SHIP). """
        from difflib import SequenceMatcher
        want = norm_text(word)
        best = None
        for t, b in lines:
            r = SequenceMatcher(None, norm_text(t), want).ratio()
            if r >= min_ratio and (best is None or r > best[0]):
                best = (r, b)
        return best[1] if best else None

    def _wait_journal(self, test, secs: float) -> bool:
        t_end = time.monotonic() + secs
        while time.monotonic() < t_end:
            self.journal.poll()
            if test():
                return True
            sleep(0.5)
        return False

    def _load_tritium_to_ship(self):
        from EDAP_data import GuiFocusInternalPanel, GuiFocusNoFocus
        # A1 right panel, tab INVENTORY
        self._rstep('A1', "right panel - tab INVENTORY")
        self.player.press('4')
        if not self.ap.status.wait_for_gui_focus(GuiFocusInternalPanel, timeout=5):
            self._fail('rpanel', "the right panel did not open")
        sleep(0.8)
        lines = self._wait_lines('rpanel', 'INVENTORY', 5.0)
        tab = self._find_word(lines, 'INVENTORY')
        if tab is None:
            self._fail('rpanel', "tab INVENTORY not found in the right panel")
        h = tab[3] - tab[1]
        names = ('MODULES', 'FIREGROUPS', 'SHIP', 'STORAGE', 'STATUS')
        tabs = [b for t, b in lines if b != tab and abs((b[1] + b[3]) / 2 - (tab[1] + tab[3]) / 2) < h
                and any(fuzzy_contains(t, n, 0.8) for n in names)]
        last, same = None, 0
        for _ in range(9):
            if self._lit(tab) >= LIT:
                break
            lit = [b for b in tabs if self._lit(b) >= LIT]
            cur = lit[0] if lit else None  # none: the first tab (icon, no text) left of MODULES
            same = same + 1 if cur == last else 0
            if same > 2:
                self._fail('rpanel', "the tab does not change")
            last = cur
            self.player.press('q' if cur is not None and cur[0] > tab[0] else 'e')
            sleep(0.6)
        else:
            self._fail('rpanel', "tab INVENTORY could not be selected")

        # A2 button TRANSFER
        self._rstep('A2', "inventory - TRANSFER")
        lines = self._wait_lines('rpanel', 'TRANSFER', 4.0)
        button = self._find_word(lines, 'TRANSFER', 0.85)
        if button is None:
            self._fail('inventory', "button TRANSFER not found")
        for _ in range(5):
            if self._lit(button) >= LIT:
                break
            self._key('UI_Right')  # icons -> FILTERS -> TRANSFER (recording)
            sleep(0.5)
        else:
            self._fail('inventory', "TRANSFER could not be selected")
        self._key('UI_Select')

        # A3 transfer screen: row TRITIUM
        self._rstep('A3', "transfer - row TRITIUM")
        lines = self._wait_lines('transfer_list', 'TRANSFER ALL TO SHIP', 8.0, settle=1.0)
        if not lines:
            self._fail('transfer', "the transfer screen did not open")
        row = self._find_word(lines, 'TRITIUM', 0.85)
        if row is None:
            self._fail('transfer', "no TRITIUM in the transfer list - is tritium in the carrier cargo?")
        head = self._find(lines, 'TRANSFER ALL TO SHIP')
        rows = [b for t, b in lines if b[1] > head[3] and len(norm_text(t)) >= 3 and not norm_text(t).isdigit()]
        for _ in range(15):
            if self._lit(row) >= LIT:
                break
            lit = [b for b in rows if self._lit(b) >= LIT]
            # nothing lit in the list: the buttons below are selected (CANCEL at first) -> up
            self._key('UI_Down' if lit and lit[0][1] < row[1] else 'UI_Up')
            sleep(0.5)
        else:
            self._fail('transfer', "row TRITIUM could not be selected")

        # A4 tritium to the ship: hold left until the amount stops changing
        self._rstep('A4', "transfer - tritium to the ship")
        before = self._ship_amount(row)
        amount = before
        for i in range(6):
            self.ap.keys.send('UI_Left', hold=2.5 if i == 0 else 1.5)
            sleep(0.4)
            if self._lit(row) < LIT:
                self._fail('transfer', "row TRITIUM is no longer selected")
            now = self._ship_amount(row)
            if now is None or now == amount:
                amount = now if now is not None else amount
                break
            amount = now
        buttons = self._wait_lines('transfer_buttons', 'PENDING CHANGES', 2.0, merge=False)
        if not buttons:
            # nothing changed: ship full or no tritium in the carrier cargo
            self.log(f"Carrier: no tritium transferred to the ship (ship {amount if amount is not None else '?'} t).")
            self._key('UI_Back')
            sleep(1.0)
            self._close_right_panel()
            return
        logger.info(f"carrier refuel: ship tritium {before} -> {amount}")

        # A5 CANCEL -> CONFIRM ITEMS TRANSFER
        self._rstep('A5', "transfer - CONFIRM ITEMS TRANSFER")
        cancel = self._find_word(buttons, 'CANCEL', 0.8)
        confirm = self._find(buttons, 'CONFIRM ITEMS TRANSFER', 0.75)
        if cancel is None or confirm is None:
            self._fail('transfer', "buttons CANCEL / CONFIRM ITEMS TRANSFER not found")
        for _ in range(15):  # down from the row to the buttons (CANCEL first, recording)
            if self._lit(cancel, 0.0) >= LIT or self._lit(confirm, 0.0) >= LIT:
                break
            self._key('UI_Down')
            sleep(0.5)
        else:
            self._fail('transfer', "the buttons could not be reached")
        for _ in range(3):
            if self._lit(confirm, 0.0) >= LIT:  # slanted bar: no margin (selected 0.63, not 0.06)
                break
            self._key('UI_Right')
            sleep(0.5)
        else:
            self._fail('transfer', "CONFIRM ITEMS TRANSFER could not be selected")
        before_ev = self.journal.last_cargo_transfer
        self._key('UI_Select')
        ok = self._wait_journal(lambda: self.journal.last_cargo_transfer is not before_ev and any(
            str(x.get('Type', '')).lower() == 'tritium' and x.get('Direction') == 'toship'
            for x in (self.journal.last_cargo_transfer or {}).get('transfers', [])), 8.0)
        if not ok:
            self._fail('transfer', "no CargoTransfer of tritium in the journal")
        n = sum(int(x.get('Count', 0)) for x in self.journal.last_cargo_transfer['transfers']
                if str(x.get('Type', '')).lower() == 'tritium')
        self.log(f"Carrier: {n} t tritium loaded into the ship.")

        # A6 close the panel
        self._rstep('A6', "close the right panel")
        self._close_right_panel()

    def _close_right_panel(self):
        from EDAP_data import GuiFocusNoFocus
        self.player.press('4')
        if not self.ap.status.wait_for_gui_focus(GuiFocusNoFocus, timeout=5):
            self._fail('rpanel', "the right panel did not close")
        sleep(0.8)

    def _ship_amount(self, row) -> int | None:
        """ Ship side amount left of the TRITIUM row ('1232' at 1320/576, row 1862/596 in the recording). """
        x1, y1, x2, y2 = row
        h = y2 - y1
        left, top, width, height = self._window()
        rx1 = ref_rect('transfer_list', width, height)[0] + left
        rect = [(rx1 - left) / width, max(0, y1 - 2 * h - top) / height,
                max(rx1 + 10, x1 - 4 * h - left) / width, min(height, y2 + h - top) / height]
        res = self._ocr(rect, 'carrier_ship_amount', 1.0) or []
        nums = [int(re.sub(r'\D', '', t)) for t, _b in res if re.sub(r'\D', '', t)]
        return max(nums) if nums else None

    def _donate_tritium(self) -> bool:
        # B1 docking menu
        self._rstep('B1', "docking menu - CARRIER SERVICES")
        self._select_carrier_services()
        # B2 tile TRITIUM DEPOT
        self._rstep('B2', "station services - tile TRITIUM DEPOT")
        self._select_tile('TRITIUM DEPOT')
        # B3 DONATE TRITIUM (selected when the window opens)
        self._rstep('B3', "tritium depot - DONATE TRITIUM")
        lines = self._wait_lines('depot', 'DONATE TRITIUM', 10.0, scale=0.5, settle=1.0)  # real screen: 3.4 s, not 6.2 s
        button = self._find(lines, 'DONATE TRITIUM')
        if button is None:
            self._fail('depot', "the tritium depot did not open")
        t_end = time.monotonic() + 3.0
        while self._lit(button) < LIT:
            if time.monotonic() > t_end:
                self._fail('depot', "DONATE TRITIUM is not selected")
            sleep(0.3)
        self._key('UI_Select')
        # B4 amount + CONFIRM DEPOSIT
        self._rstep('B4', "tritium depot - CONFIRM DEPOSIT")
        lines = self._wait_lines('depot', 'CONFIRM DEPOSIT', 8.0, scale=0.5, settle=0.8)
        confirm = self._find(lines, 'CONFIRM DEPOSIT')
        if confirm is None:
            self._fail('depot', "CONFIRM DEPOSIT not found")
        units = self._find(lines, 'UNITS')
        amount = None
        if units is not None:
            above = [t for t, b in lines if b[3] <= units[1] + 4 and b[1] > units[1] - 3 * (units[3] - units[1])
                     and re.sub(r'\D', '', t)]
            amount = re.sub(r'\D', '', above[-1]) if above else None
        if amount is not None and amount.startswith('0'):
            self.log("Carrier: nothing to donate (0 units) - the ship has no tritium or the depot is full.")
            self._back_to_dock_menu()
            return True  # nothing a new attempt could change
        for _ in range(4):
            if self._lit(confirm) >= LIT:
                break
            self._key('UI_Up')  # CANCEL is selected first (recording)
            sleep(0.5)
        else:
            self._fail('depot', "CONFIRM DEPOSIT could not be selected")
        before = self.journal.last_deposit
        self._key('UI_Select')
        if not self._wait_journal(lambda: self.journal.last_deposit is not before, 8.0):
            self._fail('depot', "no CarrierDepositFuel in the journal")
        dep = self.journal.last_deposit
        self.log(f"Carrier: {dep['amount']} t tritium donated, depot now {dep['total']} t.")
        # B5 back
        self._rstep('B5', "back to the docking menu")
        self._back_to_dock_menu()
        return True

    def _save_debug_screenshot(self, name: str):
        try:
            import cv2
            os.makedirs('debug-output', exist_ok=True)
            img = self.ap.scr.get_screen_full()
            if img is not None:
                cv2.imwrite(f"debug-output/{name}_{time.strftime('%Y%m%d-%H%M%S')}.png", img)
        except Exception as e:
            if is_interrupt(e):
                raise
            logger.debug(f"carrier screenshot: {e}")

    def on_error(self, err: str):
        """ Stopped by an error: progress is saved, Discord is told. """
        try:
            self.route.save()
        except Exception as e:
            logger.warning(f"carrier route save: {e}")
        self.discord.post("Flight computer error", self.route_name(),
                          [f"The carrier autojump stopped: {err}",
                           "The progress is saved, the route resumes at "
                           f"{self.route.systems[self.route.index]['name'] if self.route.remaining() else '-'}."])
