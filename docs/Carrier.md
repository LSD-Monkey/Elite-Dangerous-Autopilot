# Fleet Carrier Autojump (Carrier tab)

EDAP flies your fleet carrier along a route of systems, like CATS (Carrier Administration and Traversal System):
it plots every carrier jump, waits for the jump, refills the tritium depot and posts the progress to Discord.

## Before the start
* Dock at your carrier. In the docking menu select **Carrier Services** (right panel on the home tab), the same
  start position as for CATS.
* Refuel (Settings > Fleet Carrier > *Refill tritium after each jump*): tritium in the **carrier cargo** and a ship
  with cargo space. Refuel mode and tritium slot are only kept for the CATS import - the checked refuel finds the
  tritium row on the screen.

## Route
* Type the systems (one per line), **Load file...** (text or a CSV of Spansh's fleet carrier router), **Import from
  CATS** (route, webhook, tritium slot, refuel mode and the key sequences of the CATS installation on this PC) or
  **Plot route** with Spansh (empty *From* = the carrier's system; the tritium use per jump is shown).
* **Start at**: the next system the carrier jumps to. It is moved on after every jump, a stopped route resumes there.

## Start
**Start Fleet Carrier Autojump** in the Carrier tab, or the mode *Fleet Carrier Autojump* on the Main tab.
Every step is checked in the journal:
* `CarrierJumpRequest` confirms the plotted jump (else the *jump_fail* sequence and a new attempt),
* `CarrierJumpCancelled` -> the jump is plotted again,
* `CarrierJump` confirms the jump, then the refuel (`CarrierDepositFuel` is logged) and the next jump after the
  FSD cool down.
* A jump that is already set when you start is taken over (no second plot).

With *Plot the carrier jumps* off, EDAP asks you to plot every jump (the name is on the clipboard) and waits.

## Stopping
Stop works at any moment, also during the OCR. The button shows *Stopping...* until the running step has finished
(at most a few seconds), then *Start* again. At the start EDAP takes the carrier's system from the journal and skips
the route systems up to it.

## Never stops on its own
The carrier mode only ends with **STOP** or at the end of the route:
* **Hang**: a step in the game (plot, refuel, way back) without progress for *Hang: go back after* (Settings >
  Fleet Carrier, default 300 s = 5 min) is interrupted by a watchdog. EDAP goes all the way back to the docking menu
  (checked; if that fails, back / panel key until the cockpit view), waits 30 s and tries again.
* **Error** (jump not plotted after 3 attempts, way back failed, ...): the same - back, 30 s, new attempt. The route
  progress is kept, a jump that is already set is taken over. Discord gets a note at most every 30 min.
* **Game gone** (connection lost, main menu, closed): waits for the game / reconnects (like the Waypoint fail-safe),
  then goes on.
* **Not docked**: checks again every minute.
* **Refuel**: a failed check gets one new attempt after 20 s; if that fails too, the route goes on.

## Plotting in the galaxy map
Done the way it was recorded in game on 12/12/2026 (jump request to Iowhairld AQ-E c25-632 in 24 s). **Every key of
the menus is pressed only after a screen check shows the right thing selected.** The system search is not read by
OCR (it read names wrong): like the ship's route (EDGalaxyMap checks `NavRoute.json`) the journal tells which system
was set - `CarrierJumpRequest`. A selected
entry, tile or button has a bright background (orange, white or yellow): EDAP measures the bright share around its
text (selected 0.77-0.92, not selected below 0.2 in the recordings).

| Step | Screen | Check before the key | Key |
|---|---|---|---|
| 1 | docking menu (cockpit) | CARRIER SERVICES is there and selected (else up/down until it is) | select |
| 2 | station services (GuiFocus 5) | tile CARRIER MANAGEMENT selected - the selection is moved tile by tile, checked after every key (recording: right, right, down) | select |
| 3 | carrier management | the label of the selected icon reads NAVIGATION (SUMMARY -> one down) | select |
| 4 | navigation panel | OPEN GALAXY MAP is there and selected | select |
| 5 | galaxy map (GuiFocus 6) | title *... CARRIER MODE \| SET DESTINATION* | - |
| 6 | search | none (keys of the ship's route): up, select, type the name, down x N (suggestion N), select | select |
| 7 | button SET CARRIER DESTINATION | mouse on it, it lights up bright yellow (else no click; only then the button is looked for by OCR) | mouse click |

After the click the game goes back to carrier management by itself ('JUMP REQUEST SUCCESSFUL'); EDAP waits for
`CarrierJumpRequest` in the journal. The right system: back with checked steps (back until the docking menu shows
CARRIER SERVICES). Another system: back to the docking menu, the same search with the next suggestion (3 at most).
A failed check stops before any further key: debug screenshot `debug-output/carrier_check_<step>_*.png`, checked way
back to the docking menu, next attempt.

The click position: recording 3440x1440: 2487, 511; other resolutions: CATS table, or set it in **Calibration &
tools**. The screen regions of the checks were measured at 3440x1440 and are scaled with the screen height.

## Refuel
Recording of 12/12/2026 19:04 (keys, journal and video). Starts `Refuel after departure` seconds after the departure
(default 212 s, carrier services back online), skipped when the depot is full (1000 t, estimated after each jump).
Every key only after its check; the selected entry is recognised by its bright background (selected 0.63-0.94,
not selected 0.02-0.17).

| Step | Screen | Check before the key | Key |
|---|---|---|---|
| A1 | right panel | GuiFocus 1, tab INVENTORY bright | FocusRightPanel, then CycleNextPanel / CyclePreviousPanel |
| A2 | INVENTORY | TRANSFER bright | right (icons -> FILTERS -> TRANSFER), select |
| A3 | transfer screen | row TRITIUM bright (CANCEL is selected first) | up |
| A4 | transfer screen | TRITIUM still bright, ship amount stops rising, PENDING CHANGES shown | hold left (to the ship) |
| A5 | transfer screen | CANCEL, then CONFIRM ITEMS TRANSFER bright | down, right, select - journal `CargoTransfer` tritium toship |
| A6 | cockpit | GuiFocus 0 | FocusRightPanel |
| B1 | docking menu | CARRIER SERVICES bright | select |
| B2 | station services | tile TRITIUM DEPOT bright | down / sideways, select |
| B3 | tritium depot | DONATE TRITIUM bright | select |
| B4 | tritium depot | amount not 0, CONFIRM DEPOSIT bright (CANCEL first) | up, select - journal `CarrierDepositFuel` |
| B5 | docking menu | back until CARRIER SERVICES | back |

Part A only runs when the ship carries less tritium than the depot misses (`Cargo.json`): a ship with 1232 t
loads once and then donates ~53 t after each jump for 20+ jumps. Nothing to load (ship full, no tritium in the
carrier cargo): back out of the transfer, part B donates what the ship has. A failed check stops the refuel before
the key (debug screenshot `carrier_check_<step>`), goes back to the docking menu and the route goes on - refuel by
hand then.

## Discord
Webhook URL in Settings > Fleet Carrier. One message per jump (or one edited message) with departure countdown,
remaining jumps, ETA and the jump stage. **Test Discord webhook** sends a test message.

## Not taken from CATS
* Power saving mode (closes and restarts the game between jumps).
* Admin interface with Frontier's CAPI (needs a Frontier login). The Carrier tab shows the carrier status from the
  journal (`CarrierStats`) instead; *Import from CATS* also reads the carrier data CATS saved.

Automating carrier jumps is against Frontier's terms of service, use at your own risk.
