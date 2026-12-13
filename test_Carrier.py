""" Tests of the Fleet Carrier Autojump (EDCarrier.py) without the game: python -m unittest test_Carrier """
import json
import os
import types
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

import EDCarrier as C


class TestSequences(unittest.TestCase):
    def test_parse(self):
        steps = C.parse_sequence("space-5\nd\n# comment\n\na:10\nbackspace\n")
        self.assertEqual(steps, [('press', 'space', 5.0), ('press', 'd', 0.1), ('hold', 'a', 10.0),
                                 ('press', 'backspace', 0.1)])

    def test_defaults_parse(self):
        for name, text in C.DEFAULT_SEQUENCES.items():
            for action, key, val in C.parse_sequence(text):
                self.assertIn(action, ('press', 'hold'), name)
                self.assertTrue(key in C.KEY_TO_BINDING or key in C.KEY_TO_SCANCODE_NAME, f"{name}: {key}")

    def test_load_squadron_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            # squadron/restock_fc.txt does not exist -> personal one
            s = C.load_sequence('restock_fc.txt', squadron=True, seq_dir=d)
            self.assertEqual(s, C.parse_sequence(C.DEFAULT_SEQUENCES['restock_fc.txt']))
            s = C.load_sequence('jump_nav_1.txt', squadron=True, seq_dir=d)
            self.assertEqual(s, C.parse_sequence(C.DEFAULT_SEQUENCES['squadron/jump_nav_1.txt']))

    def test_player_keys(self):
        class FakeKeys:
            keys = {'UI_Up': {'key': 200, 'mods': []}}

            def get_primary_scancode(self, b):
                return {'UI_Select': 57}.get(b)

            def has_binding(self, b):
                return b in self.keys

            def wait_for_focus(self):
                return 0.0

        p = C.SequencePlayer(FakeKeys())
        self.assertEqual(p._scancode('space'), 57)  # primary key of the binding
        self.assertEqual(p._scancode('w'), 200)  # binding without primary key -> EDAP binding
        self.assertEqual(p._scancode('s'), 31)  # no binding -> raw key
        self.assertEqual(p._scancode('escape'), 1)
        self.assertEqual(p._scancode('4'), 5)
        self.assertIsNone(p._scancode('nokey'))


class TestRoute(unittest.TestCase):
    CSV = ('"System Name","Distance","Distance Remaining","Tritium in tank","Tritium in market","Fuel Used",'
           '"Icy Ring","Pristine","Restock Tritium"\n'
           '"Sol","0","1000","1000","0","0","No","No","No"\n'
           '"Alpha","499.5","500.5","920","0","80","No","No","No"\n'
           '"Coratha","500.5","0","840","0","80","No","No","No"\n')

    def test_spansh_csv(self):
        s = C.parse_spansh_csv(self.CSV)
        self.assertEqual([x['name'] for x in s], ['Alpha', 'Coratha'])
        self.assertEqual(s[0]['fuel'], 80)
        r = C.CarrierRoute(s)
        self.assertEqual(r.tritium_needed(), 160)
        self.assertEqual(C.parse_route_text(self.CSV), s)

    def test_text_and_set_names(self):
        s = C.parse_route_text("  Iowhairld AQ-E c25-632\n\n\"Coratha\"\n")
        self.assertEqual([x['name'] for x in s], ['Iowhairld AQ-E c25-632', 'Coratha'])
        r = C.CarrierRoute(C.parse_spansh_csv(self.CSV), index=2)
        r.set_names(['Alpha', 'Beta'])
        self.assertEqual(r.systems[0]['fuel'], 80)
        self.assertIsNone(r.systems[1]['fuel'])
        self.assertEqual(r.index, 2)
        self.assertIsNone(r.tritium_needed(0))

    def test_save_load_eta(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'r.json')
            r = C.CarrierRoute([{'name': 'A', 'fuel': 1, 'distance': 2.0}, {'name': 'B', 'fuel': 1, 'distance': 2.0}],
                               1, 'x')
            r.save(p)
            r2 = C.CarrierRoute.load(p)
            self.assertEqual((r2.names, r2.index, r2.remaining()), (['A', 'B'], 1, 1))
        now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
        r = C.CarrierRoute([{'name': n} for n in 'ABC'])
        dep = now + timedelta(minutes=5)
        self.assertEqual(r.eta(1320, dep, now), dep + timedelta(seconds=2 * 1320 + 60))
        self.assertEqual(r.eta(1320, None, now), now + timedelta(seconds=900 + 2 * 1320 + 60))


class TestJournal(unittest.TestCase):
    def _write(self, d, name, events):
        with open(os.path.join(d, name), 'a', encoding='utf-8') as f:
            for e in events:
                f.write(json.dumps(e) + "\n")

    def test_events(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        ts = lambda dt: dt.strftime('%Y-%m-%dT%H:%M:%SZ')
        with tempfile.TemporaryDirectory() as d:
            self._write(d, 'Journal.2026-12-12T010000.01.log', [
                {'timestamp': ts(now), 'event': 'CarrierStats', 'CarrierID': 9, 'CarrierType': 'FleetCarrier',
                 'Name': 'OTHER', 'Callsign': 'AAA-111', 'FuelLevel': 100},
                {'timestamp': ts(now), 'event': 'CarrierStats', 'Name': 'PAX', 'Callsign': 'PAXG', 'CarrierID': 7,
                 'CarrierType': 'SquadronCarrier',
                 'FuelLevel': 629, 'SpaceUsage': {'TotalCapacity': 25000, 'FreeSpace': 24995},
                 'Finance': {'CarrierBalance': 123}},
                {'timestamp': ts(now), 'event': 'CarrierJumpRequest', 'SystemName': 'Coratha', 'CarrierID': 7,
                 'CarrierType': 'SquadronCarrier', 'DepartureTime': ts(now + timedelta(minutes=15))},
                # login: location event of the OTHER carrier must not count as the jump
                {'timestamp': ts(now + timedelta(seconds=5)), 'event': 'CarrierLocation', 'CarrierID': 9,
                 'CarrierType': 'FleetCarrier', 'StarSystem': 'Sol'},
            ])
            j = C.CarrierJournal(d)
            j.prime()
            self.assertEqual(j.fuel, 629)
            self.assertEqual(j.carrier_type, 'SquadronCarrier')
            self.assertEqual(j.carrier_summary()['type'], 'squadron')
            self.assertEqual(j.pending_request()['system'], 'Coratha')
            self.assertEqual(j.carrier_summary()['free_space'], 24995)
            # half written line is not read
            with open(os.path.join(d, 'Journal.2026-12-12T010000.01.log'), 'a', encoding='utf-8') as f:
                f.write('{"timestamp":"x", "event":"CarrierJumpCancel')
            self.assertEqual(j.poll(), [])
            with open(os.path.join(d, 'Journal.2026-12-12T010000.01.log'), 'a', encoding='utf-8') as f:
                f.write('led"}\n')
            j.poll()
            self.assertIsNone(j.pending_request())
            # new journal file is followed
            later = os.path.join(d, 'Journal.2026-12-12T020000.01.log')
            self._write(d, os.path.basename(later), [
                {'timestamp': ts(now), 'event': 'CarrierJumpRequest', 'SystemName': 'Alpha', 'CarrierID': 7,
                 'DepartureTime': ts(now + timedelta(minutes=15))},
                {'timestamp': ts(now + timedelta(minutes=16)), 'event': 'CarrierJump', 'StarSystem': 'Alpha',
                 'MarketID': 7},
                {'timestamp': ts(now), 'event': 'CarrierDepositFuel', 'CarrierID': 7, 'Amount': 200, 'Total': 829},
            ])
            os.utime(later, None)
            j.poll()
            self.assertEqual(j.last_jump['system'], 'Alpha')
            self.assertIsNone(j.pending_request())
            self.assertEqual(j.fuel, 829)
            self.assertEqual(j.last_deposit['amount'], 200)


class TestPanel(unittest.TestCase):
    """ OCR results of the panel as in the recording of 12/12/2026 (video 02-27-23, 1280x720 -> x2 zoom). """
    HEAD = ('DESTINATION INFORMATION', (100, 245, 360, 265))
    LINE = ('SET CARRIER DESTINATION', (100, 277, 355, 297))
    BUTTON = ('SET CARRIER DESTINATION', (212, 332, 467, 352))

    def test_norm(self):
        self.assertEqual(C.norm_text('Iowhairld AQ-E c25-632'), C.norm_text('IOWHAIRLD AQE C25632'))

    def test_button_lowest(self):
        items = [('SYSTEM INFORMATION', (100, 145, 315, 165)), ('IOWHAIRLD AQ-E C25-632', (100, 172, 405, 195)),
                 self.HEAD, self.LINE, self.BUTTON]
        self.assertEqual(C.find_jump_button(items), (339, 342))

    def test_button_only_line_read(self):
        x, y = C.find_jump_button([self.HEAD, self.LINE])
        self.assertEqual(x, 227)
        self.assertTrue(330 <= y <= 350, y)  # moved down onto the button

    def test_button_ocr_error(self):
        # real OCR: 'SET CARGIER DESTINATION' on the button
        items = [('DESTINATION', (1659, 486, 1788, 503)), ('INFORMATION', (1785, 485, 1923, 504)),
                 ('SET', (1658, 518, 1697, 536)), ('CARRIERDESTINATION', (1700, 519, 1915, 536)),
                 ('SET CARGIER DESTINATION', (1771, 573, 2029, 593))]
        self.assertEqual(C.find_jump_button(items), (1900, 583))

    def test_button_only_button_read(self):
        # far below the heading: taken as it is
        self.assertEqual(C.find_jump_button([self.HEAD, self.BUTTON]), (339, 342))
        self.assertIsNone(C.find_jump_button([self.HEAD]))


class TestClick(unittest.TestCase):
    """ Step 7: the click on SET CARRIER DESTINATION only when the button lights up under the mouse. """

    def _cj(self, lit_at, confirm_after=None):
        cj = C.CarrierAutojump.__new__(C.CarrierAutojump)
        g = {'pos': None, 'clicks': []}
        cj._step = lambda no, text: None
        cj._save_debug_screenshot = lambda name: None
        cj._hover = lambda pos: g.__setitem__('pos', tuple(pos))
        cj._press_left = lambda: g['clicks'].append(g['pos'])
        cj._button_lit = lambda pos: 0.91 if tuple(pos) in lit_at else 0.07
        cj._wait_confirmed = lambda c, secs: c()
        cj.jump_click_position = lambda: (2487, 511)

        def confirmed():
            return confirm_after is not None and len(g['clicks']) >= confirm_after
        return cj, g, confirmed

    def test_click_when_lit(self):
        cj, g, confirmed = self._cj({(2487, 511)}, confirm_after=1)
        cj._click_jump_button((1900, 583), confirmed)
        self.assertEqual(g['clicks'], [(2487, 511)])

    def test_ocr_position_when_click_position_not_lit(self):
        cj, g, confirmed = self._cj({(2300, 540)}, confirm_after=1)
        cj._click_jump_button((2300, 540), confirmed)
        self.assertEqual(g['clicks'], [(2300, 540)])

    def test_no_click_when_not_lit(self):
        cj, g, confirmed = self._cj(set(), confirm_after=1)
        with self.assertRaises(C.CarrierStepError):
            cj._click_jump_button((2300, 540), confirmed)
        self.assertEqual(g['clicks'], [])

    def test_second_click_when_not_taken(self):
        cj, g, confirmed = self._cj({(2487, 511)}, confirm_after=2)
        cj._click_jump_button(None, confirmed)
        self.assertEqual(g['clicks'], [(2487, 511), (2487, 511)])

    def test_button_ocr_only_when_not_lit(self):
        # lit at the click position: no OCR at all
        cj, g, confirmed = self._cj({(2487, 511)}, confirm_after=1)
        cj._jump_button_by_ocr = lambda: self.fail("no OCR when the button is lit")
        cj._click_jump_button(None, confirmed)
        self.assertEqual(g['clicks'], [(2487, 511)])
        # not lit: the button position is read once, then clicked there
        cj, g, confirmed = self._cj({(2300, 540)}, confirm_after=1)
        calls = []
        cj._jump_button_by_ocr = lambda: calls.append(1) or (2300, 540)
        cj._click_jump_button(None, confirmed)
        self.assertEqual((calls, g['clicks']), ([1], [(2300, 540)]))


class TestSearchByJournal(unittest.TestCase):
    """ The system search is checked by the journal (CarrierJumpRequest) like the ship's route by NavRoute.json,
    not by OCR of the search field / panel. """

    def _cj(self, systems_by_suggestion):
        cj = C.CarrierAutojump.__new__(C.CarrierAutojump)
        g = {'req': None, 'suggestions': [], 'back': 0, 'logs': []}
        cj.c = lambda key: 0.01 if key == 'CarrierConfirmTimeout' else C.CARRIER_DEFAULTS.get(key)
        cj.log = lambda m, voice=False: g['logs'].append(m)
        cj._save_debug_screenshot = lambda name: None
        cj._open_carrier_map = lambda: None
        cj._back_to_dock_menu = lambda *a, **k: g.__setitem__('back', g['back'] + 1)
        cj._search_and_select = lambda target, result_no=1: g['suggestions'].append(result_no)

        def click(ocr_pos=None, confirmed=None):
            system = systems_by_suggestion.get(g['suggestions'][-1])
            if system:
                g['req'] = {'system': system}
        cj._click_jump_button = click
        return cj, g

    def test_first_suggestion_right(self):
        cj, g = self._cj({1: 'Iowhairld AQ-E c25-632'})
        cj._plot_in_game('Iowhairld AQ-E c25-632', lambda: True, lambda: g['req'])
        self.assertEqual((g['suggestions'], g['back']), ([1], 0))

    def test_wrong_system_next_suggestion(self):
        cj, g = self._cj({1: 'Iowhairld AQ-E c25-636', 2: 'Iowhairld AQ-E c25-632'})
        cj._plot_in_game('Iowhairld AQ-E c25-632', lambda: True, lambda: g['req'])
        self.assertEqual((g['suggestions'], g['back']), ([1, 2], 1))
        self.assertIn('c25-636', g['logs'][0])

    def test_all_wrong(self):
        cj, g = self._cj({1: 'A', 2: 'B', 3: 'C'})
        with self.assertRaises(C.CarrierStepError):
            cj._plot_in_game('Iowhairld AQ-E c25-632', lambda: False, lambda: g['req'])
        self.assertEqual(g['suggestions'], [1, 2, 3])

    def test_no_request_left_to_plot_jump(self):
        cj, g = self._cj({})
        cj._plot_in_game('Iowhairld AQ-E c25-632', lambda: False, lambda: g['req'])
        self.assertEqual(g['suggestions'], [1])

    def test_search_keys_without_ocr(self):
        import pyautogui
        cj = C.CarrierAutojump.__new__(C.CarrierAutojump)
        keys = []
        cj._step = lambda *a, **k: None
        cj._key = keys.append
        cj._lines = cj._ocr = lambda *a, **k: self.fail("no OCR in the system search")
        cj.ap = types.SimpleNamespace(keys=types.SimpleNamespace(wait_for_focus=lambda: None))
        old_tw, old_sleep = pyautogui.typewrite, C.sleep
        pyautogui.typewrite = lambda t, interval=0: keys.append(f"type {t}")
        C.sleep = lambda s: None
        try:
            cj._search_and_select('Iowhairld AQ-E c25-632', 2)
        finally:
            pyautogui.typewrite, C.sleep = old_tw, old_sleep
        self.assertEqual(keys, ['UI_Up', 'UI_Select', 'type IOWHAIRLD AQ-E C25-632', 'UI_Down', 'UI_Down',
                                'UI_Select'])


class TestChecks(unittest.TestCase):
    """ Screen checks, values measured on the recordings of 12/12/2026 at 3440x1440. """

    def test_ref_rect(self):
        self.assertEqual(C.ref_rect('dock_menu', 3440, 1440), (1350, 860, 2100, 1320))
        x1, y1, x2, y2 = C.ref_rect('dock_menu', 1920, 1080)  # scaled to the height, centred
        self.assertEqual((y1, y2), (645, 990))
        self.assertAlmostEqual((x1 + x2) / 2, 960 + (1725 - 1720) * 0.75, delta=1)

    def test_lit_fraction(self):
        import numpy as np
        lit = np.zeros((20, 100, 3), dtype=np.uint8)
        lit[:] = (7, 99, 221)  # orange background of a selected entry (BGR)
        dark = np.zeros((20, 100, 3), dtype=np.uint8)
        dark[8:12, 10:90] = (0, 120, 230)  # only the text strokes are bright
        self.assertGreater(C.lit_fraction(lit), C.LIT)
        self.assertLess(C.lit_fraction(dark), C.LIT)
        self.assertEqual(C.lit_fraction(None), 0.0)

    def test_tile_key_like_the_recording(self):
        # label boxes of the station services tiles (recording, 3440x1440)
        uc = (748, 614, 970, 672)
        shipyard = (1182, 628, 1318, 656)
        bank = (1616, 628, 1852, 656)
        cm = (1618, 1066, 1926, 1092)
        self.assertEqual(C.tile_key(uc, cm), 'UI_Right')
        self.assertEqual(C.tile_key(shipyard, cm), 'UI_Right')
        self.assertEqual(C.tile_key(bank, cm), 'UI_Down')
        self.assertIsNone(C.tile_key(cm, cm))
        self.assertEqual(C.tile_key((1184, 1066, 1380, 1094), cm), 'UI_Right')  # crew lounge


class TestFixes1312(unittest.TestCase):
    """ Test run in game 2026-12-12 13:05-13:19. """

    def test_heading_in_two_pieces(self):
        # OCR at full size: heading and name in pieces (real OCR of the panel at 3440x1440)
        items = [('SYSTEM', (2235, 250, 2342, 275)), ('INFORMATION', (2347, 251, 2528, 272)),
                 ('IOWHAIRLD', (2237, 286, 2422, 315)), ('AQ-E', (2428, 287, 2500, 314)),
                 ('C25-632', (2508, 287, 2620, 314)), ('IOWHAIALO PSU', (2008, 300, 2208, 320)),
                 ('DESTINATION', (2238, 387, 2406, 408)), ('INFORMATION', (2414, 387, 2593, 408)),
                 ('SET', (2240, 430, 2285, 451)), ('CARRIER', (2294, 430, 2404, 451)),
                 ('DESTINATION', (2413, 430, 2581, 451)), ('SET CARSIER DESTINATION', (2388, 504, 2733, 528))]
        self.assertEqual(C.find_jump_button(items), (2560, 516))

    def test_skip_reached_systems(self):
        cj = C.CarrierAutojump.__new__(C.CarrierAutojump)
        with tempfile.TemporaryDirectory() as d:
            r = C.CarrierRoute()
            r.save = lambda *a, **k: None  # never the real configs/carrier_route.json
            r.set_names(['Iowhairld AQ-E c25-632', 'Iowhairld NA-Y c14-1059', 'Iowhaik JM-W d1-4660'])
            cj.route = r
            cj.journal = types.SimpleNamespace(location='Iowhairld NA-Y c14-1059')
            logs = []
            cj.log = lambda m, voice=False: logs.append(m)
            self.assertTrue(cj._skip_reached())
            self.assertEqual(r.index, 2)
            self.assertIn('Iowhaik JM-W d1-4660', logs[0])
            cj.journal.location = 'Iowhaik JM-W d1-4660'
            self.assertFalse(cj._skip_reached())  # end of the route
            cj.journal.location = 'Sol'
            r.index = 0
            self.assertTrue(cj._skip_reached())
            self.assertEqual(r.index, 0)

    def test_journal_location(self):
        with tempfile.TemporaryDirectory() as d:
            ev = [{"timestamp": "2026-12-12T02:08:10Z", "event": "CarrierStats", "CarrierID": 7, "CarrierType":
                   "SquadronCarrier", "FuelLevel": 511},
                  {"timestamp": "2026-12-12T02:08:10Z", "event": "CarrierLocation", "CarrierID": 7,
                   "StarSystem": "Iowhairld NA-Y c14-1059"}]
            with open(os.path.join(d, 'Journal.2026-12-12T014234.01.log'), 'w') as f:
                f.write("\n".join(json.dumps(e) for e in ev) + "\n")
            j = C.CarrierJournal(d)
            j.prime()
            self.assertEqual(j.location, 'Iowhairld NA-Y c14-1059')

    def test_ocr_lets_stop_through(self):
        import OCR as O

        class EDAP_Interrupt(Exception):
            pass

        class Stop(EDAP_Interrupt):
            pass
        o = O.OCR.__new__(O.OCR)
        o._lock = __import__('threading').RLock()
        o.ap = types.SimpleNamespace(debug_ocr=False, config={'OCRMobile': False})

        def predict(img):
            raise Stop()
        o.paddleocr = types.SimpleNamespace(predict=predict)
        o._reinit_paddleocr = lambda: self.fail("no re-init during the stop")
        import numpy as np
        with self.assertRaises(Stop):
            o.image_ocr(np.zeros((10, 10, 4), dtype=np.uint8))
        self.assertTrue(o._reinit_pending)


class TestTritiumAfterJump(unittest.TestCase):
    """ The game reports the depot (CarrierStats) only when carrier management is opened: after a jump the level was
    one jump behind. Real journal of 12/12/2026, squadron carrier PAXG. """
    CID = 3702117376

    def _ev(self, t, e, **kw):
        return dict(timestamp=f"2026-12-12T{t}Z", event=e, **kw)

    def _stats(self, t, fuel):
        return self._ev(t, 'CarrierStats', CarrierID=self.CID, CarrierType='SquadronCarrier', FuelLevel=fuel)

    def _jump(self, t, system, pos):
        return [self._ev(t, 'CarrierLocation', CarrierID=self.CID, StarSystem=system),
                self._ev(t, 'CarrierJump', MarketID=self.CID, StarSystem=system, StarPos=pos, Docked=True)]

    def test_estimate_like_the_journal(self):
        j = C.CarrierJournal('.')
        evs = [self._ev('00:40:00', 'Location', StationType='FleetCarrier', MarketID=self.CID, StarSystem='A',
                        StarPos=[0.0, 0.0, 0.0]),
               self._stats('01:00:00', 617)]
        evs += self._jump('01:43:10', 'B', [499.66, 0.0, 0.0])     # 53 t
        evs += [self._stats('01:52:41', 564)]
        evs += self._jump('02:08:10', 'C', [499.66, 483.62, 0.0])  # 52 t
        evs += [self._stats('02:09:59', 512)]
        for e in evs:
            j._process(e)
        self.assertEqual(j.fuel, 512)
        self.assertFalse(j.fuel_info()['estimated'])
        # next jump 499.73 ly: before the report the level must already be 512 - 53
        for e in self._jump('12:48:10', 'D', [499.66, 483.62, 499.73]):
            j._process(e)
        fi = j.fuel_info()
        self.assertTrue(fi['estimated'])
        self.assertEqual(fi['fuel'], 459)
        self.assertEqual(fi['reported'], 512)
        j._process(self._stats('12:50:51', 459))  # the game confirms it
        self.assertEqual(j.fuel_info(), {'fuel': 459, 'reported': 459, 'estimated': False, 'jumps': 0,
                                         'per_jump': 53})

    def test_login_is_no_jump(self):
        j = C.CarrierJournal('.')
        j._process(self._ev('12:00:00', 'CarrierLocation', CarrierID=self.CID, StarSystem='A'))
        j._process(self._stats('12:01:00', 511))
        j._process(self._ev('17:12:10', 'CarrierLocation', CarrierID=self.CID, StarSystem='A'))  # login
        self.assertEqual(j.fuel_info()['jumps'], 0)
        self.assertEqual(j.fuel, 511)

    def test_unknown_usage_keeps_the_report(self):
        j = C.CarrierJournal('.')
        j._process(self._ev('12:00:00', 'CarrierLocation', CarrierID=self.CID, StarSystem='A'))
        j._process(self._stats('12:01:00', 511))
        j._process(self._ev('12:48:10', 'CarrierLocation', CarrierID=self.CID, StarSystem='B'))
        self.assertEqual(j.fuel_info()['fuel'], 511)  # nothing learned yet: no guess
        self.assertFalse(j.fuel_info()['estimated'])
        j.route_fuel = {'B': 40}  # the route knows the jump
        self.assertEqual(j.fuel_info()['fuel'], 471)

    def test_deposit_teaches_the_last_jump(self):
        # live test 12/12/2026 19:33: estimated 947 t, the deposit of 54 t to 1000 t shows 946 t before it
        j = C.CarrierJournal('.')
        j._process(self._ev('17:00:00', 'Location', StationType='FleetCarrier', MarketID=self.CID, StarSystem='A',
                            StarPos=[0.0, 0.0, 0.0]))
        j._process(self._stats('17:01:00', 1000))
        for e in self._jump('18:22:10', 'B', [499.99, 0.0, 0.0]):
            j._process(e)
        j.usage_by_id[self.CID] = 53
        self.assertEqual(j.fuel, 947)
        j._process(self._ev('18:33:31', 'CarrierDepositFuel', CarrierID=self.CID, Amount=54, Total=1000))
        self.assertEqual(j.usage_by_id[self.CID], 54)
        self.assertEqual(j.fuel_info()['fuel'], 1000)
        self.assertFalse(j.fuel_info()['estimated'])

    def test_deposit_resets(self):
        j = C.CarrierJournal('.')
        j._process(self._ev('12:00:00', 'CarrierLocation', CarrierID=self.CID, StarSystem='A'))
        j._process(self._stats('12:01:00', 511))
        j.usage_by_id[self.CID] = 53
        j._process(self._ev('12:48:10', 'CarrierLocation', CarrierID=self.CID, StarSystem='B'))
        self.assertEqual(j.fuel, 458)
        j._process(self._ev('12:55:00', 'CarrierDepositFuel', CarrierID=self.CID, Amount=100, Total=558))
        self.assertEqual(j.fuel_info()['fuel'], 558)
        self.assertFalse(j.fuel_info()['estimated'])


class TestRefuel(unittest.TestCase):
    """ Checked refuel (recording 12/12/2026 19:04): journal confirmations and the skip / stop rules. """
    CID = 3702117376

    def _cj(self, fuel=299, ship=0):
        j = C.CarrierJournal('.')
        j._process({'timestamp': '2026-12-12T17:00:00Z', 'event': 'CarrierStats', 'CarrierID': self.CID,
                    'FuelLevel': fuel})
        j.poll = lambda: []
        j.ship_tritium = lambda: ship
        cj = C.CarrierAutojump.__new__(C.CarrierAutojump)
        cj.journal, cj.status, cj.cfg = j, {}, {}
        cj.logs = []
        cj.log = lambda m, voice=False: cj.logs.append(m)
        cj.set_status = lambda *a, **k: None
        cj._focus = lambda: 0
        return cj

    def test_journal_cargo_transfer(self):
        j = C.CarrierJournal('.')
        j._process({'timestamp': '2026-12-12T18:04:36Z', 'event': 'CargoTransfer',
                    'Transfers': [{'Type': 'tritium', 'Count': 1232, 'Direction': 'toship'}]})
        self.assertEqual(j.last_cargo_transfer['transfers'][0]['Count'], 1232)

    def test_ship_tritium_from_cargo_json(self):
        import tempfile, json as js
        with tempfile.TemporaryDirectory() as d:
            j = C.CarrierJournal(d)
            self.assertIsNone(j.ship_tritium())
            with open(os.path.join(d, 'Cargo.json'), 'w') as f:
                js.dump({'Vessel': 'Ship', 'Count': 531, 'Inventory': [
                    {'Name': 'tritium', 'Name_Localised': 'Tritium', 'Count': 531, 'Stolen': 0}]}, f)
            self.assertEqual(j.ship_tritium(), 531)

    def test_full_depot_no_keys(self):
        cj = self._cj(fuel=1000)
        cj._load_tritium_to_ship = cj._donate_tritium = lambda: self.fail('no key may be pressed')
        self.assertTrue(cj.refuel())

    def test_transfer_only_when_needed(self):
        calls = []
        cj = self._cj(fuel=947, ship=531)  # one jump since full, ship still has 531 t
        cj._load_tritium_to_ship = lambda: calls.append('load')
        cj._donate_tritium = lambda: calls.append('donate') or True
        self.assertTrue(cj.refuel())
        self.assertEqual(calls, ['donate'])
        cj = self._cj(fuel=299, ship=0)
        cj._load_tritium_to_ship = lambda: calls.append('load')
        cj._donate_tritium = lambda: calls.append('donate') or True
        cj.refuel()
        self.assertEqual(calls, ['donate', 'load', 'donate'])

    def test_failed_check_goes_back_and_route_goes_on(self):
        cj = self._cj()
        back = []

        def load():
            raise C.CarrierStepError("check 'transfer' failed: CONFIRM ITEMS TRANSFER could not be selected")
        cj._load_tritium_to_ship = load
        cj._donate_tritium = lambda: self.fail('no donate after a failed check')
        cj._back_to_dock_menu = lambda: back.append(1)
        self.assertFalse(cj.refuel())
        self.assertEqual(back, [1])
        self.assertIn('stopped before a wrong key', cj.logs[-1])

    def test_find_word(self):
        lines = [('TRANSFERMODE', (1, 1, 2, 2)), ('TRANSFERALLTOSHIP', (3, 3, 4, 4)), ('TRANSFER', (5, 5, 6, 6))]
        self.assertEqual(C.CarrierAutojump._find_word(lines, 'TRANSFER', 0.85), (5, 5, 6, 6))
        self.assertEqual(C.CarrierAutojump._find_word([('TRITIUM', (1, 1, 2, 2)), ('TRITIUMDEPOT', (3, 3, 4, 4))],
                                                      'TRITIUM', 0.85), (1, 1, 2, 2))


class EDAP_Interrupt(Exception):  # stand-ins with ED_AP's class names (matched by name)
    pass


class EDAP_GameNotRunning(EDAP_Interrupt):
    pass


class TestNeverStop(unittest.TestCase):
    """ Carrier mode: a hang -> back + new attempt after CarrierHangTimeout; errors never end it, only STOP. """

    def _cj(self, results, timeout=300):
        cj = C.CarrierAutojump.__new__(C.CarrierAutojump)
        cj.cfg = {'CarrierHangTimeout': timeout}
        cj.route = types.SimpleNamespace(destination='X')
        cj.discord = types.SimpleNamespace(post=lambda *a, **k: None)
        cj.logs, cj.recovered, cj.games = [], [], []
        cj.log = lambda m, voice=False: cj.logs.append(m)
        cj.set_status = lambda *a, **k: None
        cj.wait = lambda secs, step=1.0: None
        cj._safe_recover = lambda shot: cj.recovered.append(shot)
        cj._wait_for_game = lambda: cj.games.append(1)
        it = iter(results)

        def run_route():
            r = next(it)
            if isinstance(r, BaseException):
                raise r
            return r
        cj._run_route = run_route
        return cj

    def test_errors_and_hang_do_not_stop(self):
        cj = self._cj([RuntimeError('could not plot the carrier jump to Y after 3 attempts'), C.CarrierHang(),
                       'not_docked', 'done'])
        cj.run()  # returns normally (route complete) - no exception
        self.assertEqual(cj.recovered, ['carrier_error', 'carrier_hang'])
        self.assertTrue(any('does not stop' in m for m in cj.logs))

    def test_stop_by_commander_ends(self):
        cj = self._cj([EDAP_Interrupt()])
        with self.assertRaises(EDAP_Interrupt):
            cj.run()

    def test_game_gone_waits_and_goes_on(self):
        cj = self._cj([EDAP_GameNotRunning(), 'done'])
        cj.run()
        self.assertEqual(cj.games, [1])

    def test_watchdog_interrupts_a_hung_step(self):
        import threading, time as tm
        cj = self._cj([], timeout=0.5)
        cj._thread = threading.current_thread()
        cj._wd_stop = threading.Event()
        threading.Thread(target=cj._watchdog, daemon=True).start()
        try:
            with self.assertRaises(C.CarrierHang):
                with cj._in_game('refuelling tritium'):
                    t_end = tm.monotonic() + 8
                    while tm.monotonic() < t_end:
                        tm.sleep(0.05)
        finally:
            cj._wd_stop.set()
        self.assertEqual(cj._hang_what, 'refuelling tritium')
        self.assertIsNone(cj._busy)

    def test_hang_passes_is_interrupt(self):
        self.assertTrue(C.is_interrupt(C.CarrierHang()))


class TestMisc(unittest.TestCase):
    def test_positions(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'pos.json')
            self.assertEqual(C.position_for('jump', 3440, 1440, p), (2487, 511))  # recording 12/12/2026
            self.assertEqual(C.position_for('search', 3840, 2160, p), (1860, 230))  # scaled 1920x1080
            C.save_position(3440, 1440, 'jump', 2500, 500, p)
            self.assertEqual(C.position_for('jump', 3440, 1440, p), (2500, 500))

    def test_stage_list(self):
        s = C.DiscordNotifier.stage_list(['A', 'B', 'C'], 1)
        self.assertEqual(s, "~~A~~\n**B...**\nC")
        self.assertFalse(C.DiscordNotifier('', False).enabled)

    def test_capi(self):
        c = C.carrier_from_capi({'name': {'vanityName': '5041582047414c41434954494341', 'callsign': 'H7G-G6G'},
                                 'fuel': 622, 'cargo': [{'commodity': 'Tritium', 'qty': 300}],
                                 'capacity': {'freeSpace': 24995}, 'currentStarSystem': 'Sol'})
        self.assertEqual((c['name'], c['fuel'], c['tritium_cargo']), ('PAX GALACITICA', 622, 300))

    def test_cats_import(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'CATS', 'sequences', 'squadron'))
            os.makedirs(os.path.join(d, 'settings'))
            with open(os.path.join(d, 'CATS', 'settings.txt'), 'w') as f:
                f.write("webhook_url=\njournal_directory=C:\\x\\\ntritium_slot=3\nroute_file=route.txt\n")
            with open(os.path.join(d, 'CATS', 'route.txt'), 'w') as f:
                f.write("A\nB\nCoratha")
            with open(os.path.join(d, 'settings', 'settings.ini'), 'w') as f:
                f.write("auto-plot-jumps=true\ndisable-refuel=true\nrefuel-mode=2\nsingle-discord-message=false\n")
            old = C.SEQUENCE_DIR
            C.SEQUENCE_DIR = os.path.join(d, 'out')
            try:
                with open(os.path.join(d, 'CATS', 'sequences', 'squadron', 'jump_nav_1.txt'), 'w') as f:
                    f.write("space-5\nd")
                res = C.import_from_cats(d)
                self.assertTrue(os.path.isfile(os.path.join(d, 'out', 'squadron', 'jump_nav_1.txt')))
            finally:
                C.SEQUENCE_DIR = old
            self.assertEqual(res['route'], ['A', 'B', 'Coratha'])
            s = res['settings']
            self.assertEqual((s['CarrierTritiumSlot'], s['CarrierRefuel'], s['CarrierRefuelMode']),
                             (3, False, 'Squadron'))
            self.assertEqual(res['sequences'], 1)


if __name__ == '__main__':
    unittest.main()
