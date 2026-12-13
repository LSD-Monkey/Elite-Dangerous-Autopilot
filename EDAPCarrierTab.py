from __future__ import annotations

"""
Carrier tab of the EDAP GUI: Fleet Carrier Autojump (the CATS traversal system).

Route editor (text, Spansh CSV, Spansh fleet carrier router, import from the CATS installation), start system,
tritium/ETA estimate, carrier status from the journal, click position of the jump button, Discord test.
"""

import os
import threading
import tkinter as tk
from datetime import datetime, timezone, timedelta
from tkinter import filedialog as fd
from tkinter import messagebox
from tkinter import ttk

from tktooltip import ToolTip

from EDCarrier import (CarrierRoute, CarrierJournal, DiscordNotifier, import_from_cats, parse_route_text,
                       parse_spansh_csv, spansh_carrier_route, save_position, position_for, ensure_default_sequences,
                       CATS_DIR, SEQUENCE_DIR)
from EDlogger import logger

TIP_STYLE = dict(delay=0.6, bg="#808080", fg="#FFFFFF")
BEFORE_FIRST = "Before the first system"


class CarrierTab:

    def __init__(self, gui, parent: ttk.Frame):
        self.gui = gui
        self.ap = gui.ed_ap
        self.parent = parent
        self.route = CarrierRoute.load()
        self.journal = None
        self._busy = False
        self._was_running = False

        parent.grid_columnconfigure(0, weight=3)
        parent.grid_columnconfigure(1, weight=2)

        # --- route ----------------------------------------------------------------------------------------------------
        blk = ttk.LabelFrame(parent, text="ROUTE  (one system per line)", padding=(10, 5))
        blk.grid(row=0, column=0, rowspan=2, padx=10, pady=5, sticky="NSEW")
        blk.grid_columnconfigure(0, weight=1)
        blk.grid_rowconfigure(1, weight=1)

        bar = ttk.Frame(blk)
        bar.grid(row=0, column=0, columnspan=2, sticky="EW", pady=(0, 4))
        b = ttk.Button(bar, text="Load file...", command=self.load_file)
        b.pack(side="left", padx=2)
        self._tip(b, "Text file (one system per line) or a CSV of Spansh's fleet carrier router.")
        b = ttk.Button(bar, text="Import from CATS", command=self.import_cats)
        b.pack(side="left", padx=2)
        self._tip(b, f"Takes route, settings (webhook, tritium slot, refuel mode, ...) and the key sequences of the "
                     f"CATS installation on this PC:\n{CATS_DIR}")
        b = ttk.Button(bar, text="Save route", command=self.save_route)
        b.pack(side="right", padx=2)
        b = ttk.Button(bar, text="Clear", command=self.clear_route)
        b.pack(side="right", padx=2)

        self.txt = tk.Text(blk, width=40, height=16, wrap="none", undo=True)
        self.txt.grid(row=1, column=0, sticky="NSEW")
        sb = ttk.Scrollbar(blk, command=self.txt.yview)
        sb.grid(row=1, column=1, sticky="NS")
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.bind("<<Modified>>", self._on_text_modified)

        frm = ttk.Frame(blk)
        frm.grid(row=2, column=0, columnspan=2, sticky="EW", pady=(6, 2))
        frm.grid_columnconfigure(1, weight=1)
        ttk.Label(frm, text="Start at:").grid(row=0, column=0, sticky="W")
        self.start_var = tk.StringVar()
        self.start_combo = ttk.Combobox(frm, textvariable=self.start_var, state="readonly")
        self.start_combo.grid(row=0, column=1, sticky="EW", padx=4)
        self.start_combo.bind("<<ComboboxSelected>>", self._on_start_select)
        self._tip(self.start_combo, "The next system the carrier jumps to. Choose a system on the route if the carrier "
                                    "is already part of the way. Set automatically after every jump.")
        self.info = ttk.Label(blk, text="-", foreground="#9a9a9a", justify=tk.LEFT, wraplength=430)
        self.info.grid(row=3, column=0, columnspan=2, sticky="W", pady=(4, 0))

        # Spansh router
        sp = ttk.LabelFrame(blk, text="Spansh fleet carrier router", padding=(6, 4))
        sp.grid(row=4, column=0, columnspan=2, sticky="EW", pady=(8, 0))
        sp.grid_columnconfigure(1, weight=1)
        ttk.Label(sp, text="From:").grid(row=0, column=0, sticky="W")
        self.sp_from = ttk.Entry(sp)
        self.sp_from.grid(row=0, column=1, sticky="EW", padx=4, pady=2)
        ttk.Label(sp, text="To:").grid(row=1, column=0, sticky="W")
        self.sp_to = ttk.Entry(sp)
        self.sp_to.grid(row=1, column=1, sticky="EW", padx=4, pady=2)
        self._tip(self.sp_to, "Destination; several destinations separated by ';'.")
        self.sp_btn = ttk.Button(sp, text="Plot route", command=self.plot_spansh)
        self.sp_btn.grid(row=0, column=2, rowspan=2, padx=4, sticky="NS")
        self._tip(self.sp_btn, "Plots the route with spansh.co.uk (with the tritium use per jump). 'From' is the "
                               "carrier's current system if empty. The used capacity is taken from the journal.")

        # --- status ---------------------------------------------------------------------------------------------------
        st = ttk.LabelFrame(parent, text="CARRIER", padding=(10, 5))
        st.grid(row=0, column=1, padx=10, pady=5, sticky="NSEW")
        st.grid_columnconfigure(1, weight=1)
        self.live = {}
        rows = (('name', 'Carrier'), ('fuel', 'Tritium (depot)'), ('space', 'Free space'), ('balance', 'Balance'),
                ('request', 'Jump set to'), ('departure', 'Departure'), ('activity', 'Autojump'),
                ('eta', 'Route ETA'))
        for r, (key, label) in enumerate(rows):
            ttk.Label(st, text=label + ":", foreground="#9a9a9a").grid(row=r, column=0, sticky="NW", padx=2, pady=1)
            self.live[key] = ttk.Label(st, text="-", wraplength=260, justify=tk.LEFT)
            self.live[key].grid(row=r, column=1, sticky="W", padx=2, pady=1)
        self.run_btn = ttk.Button(st, text="Start Fleet Carrier Autojump", style="Accent.TButton",
                                  command=self.toggle_run)
        self.run_btn.grid(row=len(rows), column=0, columnspan=2, sticky="EW", pady=(8, 2))
        self._tip(self.run_btn, "Dock at your carrier, select 'Carrier Services' in the docking menu (right panel on "
                                "the home tab), then start. Same as the mode 'Fleet Carrier Autojump' on the Main "
                                "tab. Stopping keeps the progress.")

        # --- tools ----------------------------------------------------------------------------------------------------
        tl = ttk.LabelFrame(parent, text="CALIBRATION & TOOLS", padding=(10, 5))
        tl.grid(row=1, column=1, padx=10, pady=5, sticky="NSEW")
        tl.grid_columnconfigure([0, 1], weight=1)
        ttk.Label(tl, foreground="#9a9a9a", wraplength=300, justify=tk.LEFT,
                  text="The system is searched with the keyboard like the ship's route. The jump is started by a "
                       "mouse click on SET CARRIER DESTINATION (position of the recording for 3440x1440, CATS table "
                       "for other resolutions). To change it: press the button, then click the jump button in Elite.").grid(row=0, column=0, columnspan=2,
                                                                            sticky="W", pady=(0, 4))
        b = ttk.Button(tl, text="Set: jump button click position",
                       command=lambda: self.capture_position('jump', 'SET CARRIER DESTINATION'))
        b.grid(row=1, column=0, columnspan=2, sticky="EW", padx=2, pady=2)
        self.pos_lbl = ttk.Label(tl, text="", foreground="#9a9a9a", wraplength=300, justify=tk.LEFT)
        self.pos_lbl.grid(row=3, column=0, columnspan=2, sticky="W")
        b = ttk.Button(tl, text="Test Discord webhook", command=self.test_discord)
        b.grid(row=4, column=0, sticky="EW", padx=2, pady=(8, 2))
        b = ttk.Button(tl, text="Open key sequences", command=self.open_sequences)
        b.grid(row=4, column=1, sticky="EW", padx=2, pady=(8, 2))
        self._tip(b, "The CATS key sequences (jump_nav_1, restock_fc, ...). Edit them if your menus differ.")
        ttk.Label(tl, foreground="#9a9a9a", wraplength=300, justify=tk.LEFT,
                  text="Options: Settings tab > Fleet Carrier.").grid(row=5, column=0, columnspan=2, sticky="W",
                                                                      pady=(6, 0))

        self._fill_text_from_route()
        self._show_positions()
        threading.Thread(target=self._init_journal, name="CarrierJournalInit", daemon=True).start()
        parent.after(2000, self._update_live)

    # --- helpers ------------------------------------------------------------------------------------------------------
    @staticmethod
    def _tip(widget, text):
        ToolTip(widget, msg=text, **TIP_STYLE)

    def log(self, msg):
        self.gui.callback('log', msg)

    def _running(self) -> bool:
        return bool(self.ap.carrier_assist_enabled)

    def _text_names(self) -> list[str]:
        return [ln.strip() for ln in self.txt.get("1.0", tk.END).splitlines() if ln.strip()]

    def _fill_text_from_route(self):
        self.txt.delete("1.0", tk.END)
        self.txt.insert("1.0", "\n".join(self.route.names))
        self.txt.edit_modified(False)
        self._refresh_start()

    def _refresh_start(self):
        names = self.route.names
        self.start_combo['values'] = [BEFORE_FIRST] + names
        if not names:
            self.start_var.set(BEFORE_FIRST)
        elif self.route.index >= len(names):
            self.start_var.set(f"(route complete)")
        else:
            self.start_var.set(names[self.route.index] if self.route.index > 0 else BEFORE_FIRST)
        self._refresh_info()

    def _refresh_info(self):
        r = self.route
        if not r.systems:
            self.info.configure(text="No route. Type systems, load a file, import from CATS or plot with Spansh.")
            return
        parts = [f"{len(r.systems)} systems, {r.remaining()} jump(s) left to {r.destination}."]
        need = r.tritium_needed()
        fuel = self.journal.fuel if self.journal else None
        per_jump = self.journal.fuel_info()['per_jump'] if self.journal else None
        if per_jump:
            # usage learned from this carrier's own jumps (journal): better than Spansh for a squadron carrier
            need = per_jump * r.remaining()
            parts.append(f"Tritium needed: {need} t ({per_jump} t per jump, learned from the journal)"
                         + (f", depot {fuel} t" if fuel is not None else "") + ".")
        elif need is not None:
            parts.append(f"Tritium needed: {need} t" + (f" (depot {fuel} t)" if fuel is not None else "") + ".")
            if self.journal is not None and self.journal.carrier_type == 'SquadronCarrier':
                parts.append("(Spansh calculates the tritium of a personal carrier.)")
        dist = [s.get('distance') for s in r.systems[r.index:]]
        if dist and all(d is not None for d in dist):
            parts.append(f"Distance: {sum(dist):,.0f} ly.")
        eta = r.eta(float(self.ap.config.get('CarrierJumpInterval', 1320)))
        if eta:
            parts.append(f"Duration if started now: ~{self._fmt_td(eta - datetime.now(timezone.utc))} "
                         f"(arrival {eta.astimezone().strftime('%a %H:%M')}).")
        self.info.configure(text=" ".join(parts))

    @staticmethod
    def _fmt_td(td: timedelta) -> str:
        s = int(max(0, td.total_seconds()))
        return f"{s // 3600} h {s % 3600 // 60:02d} min"

    def _on_text_modified(self, _event=None):
        if not self.txt.edit_modified():
            return
        self.txt.edit_modified(False)
        if self._running():
            return
        self.route.set_names(self._text_names())
        self._refresh_start()

    def _on_start_select(self, _event=None):
        if self._running():
            self.log("Carrier: the start system can not be changed while the autojump runs.")
            self._refresh_start()
            return
        sel = self.start_var.get()
        names = self.route.names
        self.route.index = 0 if sel == BEFORE_FIRST or sel not in names else names.index(sel)
        self.route.save()
        self._refresh_info()

    def _set_route(self, systems: list[dict], source: str):
        if self._running():
            messagebox.showwarning("Carrier", "Stop the Fleet Carrier Autojump first.")
            return
        self.route = CarrierRoute(systems, 0, source)
        self.route.save()
        self._fill_text_from_route()
        self.log(f"Carrier route: {len(systems)} systems to {self.route.destination} ({source}).")

    # --- route actions ------------------------------------------------------------------------------------------------
    def load_file(self):
        path = fd.askopenfilename(title="Carrier route", filetypes=[("Route", "*.txt *.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                text = f.read()
            systems = parse_spansh_csv(text) if path.lower().endswith('.csv') else parse_route_text(text)
        except Exception as e:
            messagebox.showerror("Carrier route", f"Could not read the route:\n{e}")
            return
        self._set_route(systems, os.path.basename(path))

    def save_route(self):
        if self._running():
            return
        self.route.set_names(self._text_names())
        self.route.save()
        self._refresh_start()
        self.log(f"Carrier route saved ({len(self.route.systems)} systems).")

    def clear_route(self):
        if self._running() or not messagebox.askyesno("Carrier route", "Clear the route?"):
            return
        self._set_route([], 'empty')

    def import_cats(self):
        try:
            res = import_from_cats()
        except Exception as e:
            messagebox.showerror("Import from CATS", str(e))
            return
        cfg = self.ap.config
        for k, v in res['settings'].items():
            cfg[k] = v
        if self.gui.settings_tab is not None:
            self.gui.settings_tab.reload()
        self.gui.on_settings_dirty(True)
        if res['route']:
            self._set_route([{'name': n, 'fuel': None, 'distance': None} for n in res['route']], 'CATS route.txt')
        msg = (f"Imported from CATS: {len(res['route'])} route systems, {len(res['settings'])} settings, "
               f"{res['sequences']} key sequences.")
        for c in res['carriers']:
            msg += f"\nCarrier {c['name']} ({c['callsign']}): {c['system']}, tritium {c['fuel']} t."
        self.log(msg.replace("\n", " "))
        messagebox.showinfo("Import from CATS", msg + "\n\nSave the settings to keep them (Save All Settings).")

    def plot_spansh(self):
        if self._busy:
            return
        src = self.sp_from.get().strip()
        if not src and self.journal is not None and self.journal.last_jump:
            src = self.journal.last_jump['system']
        if not src:
            src = self.ap.jn.ship_state().get('cur_star_system', '') if hasattr(self.ap, 'jn') else ''
        dests = [d.strip() for d in self.sp_to.get().split(';') if d.strip()]
        if not src or not dests:
            messagebox.showinfo("Spansh", "Enter 'From' (or leave empty for the carrier's system) and 'To'.")
            return
        used = 0
        if self.journal is not None:
            s = self.journal.carrier_summary()
            if s.get('capacity') is not None and s.get('free_space') is not None:
                used = max(0, int(s['capacity']) - int(s['free_space']))
        self._busy = True
        self.sp_btn.configure(state='disabled')
        self.log(f"Spansh: plotting a carrier route {src} -> {' -> '.join(dests)} (used capacity {used} t)...")

        def worker():
            try:
                systems = spansh_carrier_route(src, dests, used)
                self.parent.after(0, lambda: self._set_route(systems, f"Spansh {src} -> {dests[-1]}"))
            except Exception as e:
                logger.exception("spansh carrier route")
                self.gui.callback('log', f"Spansh carrier route failed: {e}")
            finally:
                self._busy = False
                self.parent.after(0, lambda: self.sp_btn.configure(state='normal'))

        threading.Thread(target=worker, name="SpanshCarrierRoute", daemon=True).start()

    # --- run ----------------------------------------------------------------------------------------------------------
    def _stopping(self) -> bool:
        """ Stop pressed, but the engine thread is still in the carrier assist (an OCR or key press finishing). """
        return not self._running() and bool(getattr(self.ap, 'carrier_running', False))

    def toggle_run(self):
        field = 'Fleet Carrier Autojump'
        var = self.gui.checkboxvar.get(field)
        if var is None or self._stopping():
            return  # a 2nd click while stopping must not start it again (log 2026-12-12 13:08 / 13:18)
        was_running = self._running()
        if not was_running:
            if self.txt.edit_modified() or self.route.names != self._text_names():
                self.route.set_names(self._text_names())
                self.route.save()
        var.set(0 if was_running else 1)
        self.gui.check_cb(field)
        self._update_run_button()

    def _update_run_button(self):
        """ Start / Stop / Stopping... at once (the live update only runs every 3 s). While stopping the button is
        disabled and checked again every 0.3 s. """
        if self._stopping():
            self.run_btn.configure(text="Stopping...", state="disabled")
            self.parent.after(300, self._update_run_button)
        elif self._running():
            self.run_btn.configure(text="Stop Fleet Carrier Autojump", state="normal")
        else:
            self.run_btn.configure(text="Start Fleet Carrier Autojump", state="normal")

    # --- tools --------------------------------------------------------------------------------------------------------
    def _elite_size(self):
        from Screen import Screen
        rect = Screen.get_elite_window_rect()
        if rect:
            l, t, r, b = rect
            return l, t, r - l, b - t
        import ctypes
        u = ctypes.windll.user32
        return 0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1)

    def _show_positions(self):
        _l, _t, w, h = self._elite_size()
        self.pos_lbl.configure(text=f"{w}x{h}: jump button click at {position_for('jump', w, h)}")

    def capture_position(self, name: str, label: str):
        from MousePt import MousePoint
        self.log(f"Carrier: click on '{label}' in Elite (carrier galaxy map)...")

        def worker():
            try:
                x, y = MousePoint().get_location()
                l, t, w, h = self._elite_size()
                save_position(w, h, name, x - l, y - t)
                self.gui.callback('log', f"Carrier: position '{label}' saved for {w}x{h}: {x - l},{y - t}.")
                self.parent.after(0, self._show_positions)
            except Exception as e:
                self.gui.callback('log', f"Carrier: position not saved: {e}")

        threading.Thread(target=worker, name="CarrierCapture", daemon=True).start()

    def test_discord(self):
        cfg = self.ap.config
        dn = DiscordNotifier(cfg.get('CarrierDiscordWebhook', ''), False, cfg.get('CarrierDiscordImage', ''))
        if not dn.enabled:
            messagebox.showinfo("Discord", "Enter the webhook URL in Settings > Fleet Carrier first.")
            return

        def worker():
            ok = dn.post("Test", "EDAP Fleet Carrier Autojump", ["Webhook works. o7"], stage=0)
            self.gui.callback('log', "Discord test message sent." if ok else "Discord test failed (see log).")

        threading.Thread(target=worker, name="DiscordTest", daemon=True).start()

    def open_sequences(self):
        ensure_default_sequences()
        os.startfile(os.path.abspath(SEQUENCE_DIR))

    # --- live status --------------------------------------------------------------------------------------------------
    def _init_journal(self):
        try:
            jdir = os.path.dirname(self.ap.jn.current_log) if self.ap.jn.current_log else ''
            if jdir:
                j = CarrierJournal(jdir)
                j.prime()
                self.journal = j
        except Exception as e:
            logger.warning(f"carrier tab journal: {e}")

    def _update_live(self):
        try:
            self._update_live_once()
        except Exception as e:
            logger.debug(f"carrier tab live: {e}")
        finally:
            self.parent.after(3000, self._update_live)

    def _update_live_once(self):
        cj = self.ap.carrier_autojump if self._running() else None
        j = cj.journal if cj is not None else self.journal
        if j is not None and cj is None:
            j.poll()
        if j is not None:
            s = j.carrier_summary()
            if s['name'] or s['callsign']:
                kind = f", {s['type']}" if s.get('type') else ''
                self.live['name'].configure(text=f"{s['name']} ({s['callsign']}{kind})")
            if s['fuel'] is not None:
                txt = f"{s['fuel']} / 1000 t"
                if s.get('fuel_estimated'):
                    # the game reports the level only when carrier management is opened: jumps since then are
                    # subtracted with the learned usage per jump
                    txt += f" (est.: last report {s['fuel_reported']} t, {s['fuel_per_jump'] or '?'} t per jump)"
                self.live['fuel'].configure(text=txt)
            if s['free_space'] is not None:
                self.live['space'].configure(text=f"{s['free_space']:,} t of {s['capacity']:,} t")
            if s['balance'] is not None:
                self.live['balance'].configure(text=f"{s['balance']:,} Cr")
            p = j.pending_request()
            if p:
                self.live['request'].configure(text=p['system'])
                if p['departure']:
                    left = p['departure'] - datetime.now(timezone.utc)
                    self.live['departure'].configure(
                        text=f"{p['departure'].astimezone().strftime('%H:%M:%S')} "
                             f"(in {self._fmt_td(left) if left.total_seconds() > 0 else 'progress'})")
            else:
                self.live['request'].configure(text="-")
                self.live['departure'].configure(text="-")
        if cj is not None:
            self.live['activity'].configure(text=cj.status.get('activity', '-'))
            eta = cj.status.get('eta')
            self.live['eta'].configure(text=eta.astimezone().strftime('%a %H:%M') if eta else '-')
            self._update_run_button()
            if cj.route.index != self.route.index:
                self.route = CarrierRoute.load()
                self._refresh_start()
        else:
            self.live['activity'].configure(text="stopped")
            self.live['eta'].configure(text="-")
            self._update_run_button()
            if self._was_running:
                # the autojump saved its progress: show it
                self.route = CarrierRoute.load()
                self._fill_text_from_route()
        self._was_running = cj is not None
