# EDAP – Autopilot for Elite Dangerous

**EDAP flies your ship in Elite Dangerous for you: FSD jumps along a route, supercruise to a station, docking,
trading between stations, Robigo passenger missions and Fleet Carrier jumps – AFK, for hours.**

EDAP is an external Windows program. It reads the screen (computer vision and OCR), reads the game's journal and
status files and presses keys, just like a commander at the keyboard. It does **not** modify, inject into or read the
memory of the game.

![Main tab](screen/Main.png)

> **About this version**<br>
> This repository is an extended version of [EDAPGui by SumZer0](https://github.com/SumZer0-git/EDAPGui), which itself
> is based on [EDAutopilot by skai2](https://github.com/skai2/EDAutopilot). It contains everything of EDAPGui v1.9.3
> plus the v1.9.4 builds listed in the [ChangeLog](ChangeLog.md): trade route search, a fail-safe that keeps routes
> running, interdiction escape, respawn and reconnect, use of the in-game Supercruise Assist module, Fleet Carrier
> Autojump and a reworked GUI.

---

## What EDAP can do

| Assist | What it does | Details |
|---|---|---|
| **FSD Route Assist** | You plot a route in the Galaxy Map, EDAP does all the jumps: aligns, jumps, avoids the star, scoops fuel, honks each system and can scan for Earth-like, water and ammonia worlds. | [Main](docs/Main.md) |
| **Supercruise Assist** | Flies to the target in the system and docks at the station. Uses the in-game Supercruise Assist module if fitted, otherwise steers itself and drops out at "TO DISENGAGE". | [Supercruise Assist](docs/SupercruiseAssist.md) |
| **Waypoint Assist** | Flies a route from a waypoint file: systems, stations, buying and selling. Can repeat forever. | [Waypoints](docs/Waypoint.md), [Editor](docs/WaypointEditor.md) |
| **Trade routes** | Finds the most profitable trade routes around you (market data from Spansh or Ardent), and starts one with a click. | [Trade](docs/Trade.md) |
| **Fleet Carrier Autojump** | Jumps your fleet carrier along a route like CATS: plots every jump, refills tritium, reports to Discord. | [Carrier](docs/Carrier.md) |
| **Robigo Mines Assist** | Runs the Robigo Mines passenger mission loop including mission selection and hand-in. | [Robigo](docs/Robigo.md) |
| **AFK Combat Assist** | In a Res Zone: escapes when shields drop, redeploys fighters. | [Main](docs/Main.md) |
| **Single Waypoint Assist** | Paste a system name (from Inara, Spansh, …) and EDAP plots and flies there. On the Debug tab. | [Debug/Test](docs/DebugTest.md) |

More: voice output of what EDAP is doing, a colonisation (construction project) editor, TCE integration,
an earnings and session report, configurable hotkeys.

### Made for running unattended
- **Fail-safe**: a Waypoint or trade route does not just stop on an error. EDAP jumps out and back, waits, or
  switches to another trade route.
- **Interdictions**: submits, boosts and escapes, and jumps to another system if the same pirate keeps coming back.
- **Safety stops**: refuels when fuel is low and repairs when the hull is damaged. A planet guard keeps the ship
  away from planets.
- **Ship destroyed / connection lost**: respawns at the rebuy screen, or reconnects from the main menu, and then
  continues the route.

## Requirements
- **Windows** (Linux is not supported).
- Elite Dangerous in **borderless** window mode (windowed and fullscreen do not work).
- **Default HUD colours.**
- The **Advanced Docking Computer** for autodocking. The in-game Supercruise Assist module is optional.
- **Python 3.11** (3.9 and 3.10 may work): [Python 3.11.9 installer](https://www.python.org/downloads/release/python-3119/),
  or `winget install -e --id Python.Python.3.11`. Tick **"Add Python to PATH"** during the installation.
- The key bindings listed under [Required key bindings](#required-key-bindings).

## Installation

### Simple (just use it)
1. Click the green **<> Code** button on this page → **Download ZIP**, and unzip it to a folder of your choice.
2. Double-click **`start_ed_ap.bat`**. On the first start it creates a Python environment (`venv`) and installs
   everything. This takes several minutes.
3. Every further double-click on `start_ed_ap.bat` starts EDAP.

### Advanced (work with the code)
```sh
git clone https://github.com/LSD-Monkey/Elite-Dangerous-Autopilot.git
cd Elite-Dangerous-Autopilot
pip install -r requirements.txt      # or: install_requirements.bat
python EDAPGui.py
```
If `pip` fails, try `python -m pip install -r requirements.txt`.

### Upgrading
Copy the **`configs`** folder from the old version into the new one to keep your settings. The ChangeLog tells you
if a setting has to be changed.

## First start – do this once
1. **Calibrate** EDAP for your screen resolution: [Calibration](docs/Calibration.md). Most problems come from a
   missing calibration.
2. **Check the key bindings** (below). Make sure Elite does not use the keys Ins, Home, End and Pg Up, because EDAP
   uses them as hotkeys. Bindings that are missing are listed in `autopilot.log`.
3. In the game, set the HUD **interface brightness** to maximum, and set **Location status icons** to *show icons*.
   You find both under Right panel > SHIP > INTERFACE.
4. **Tune your ship** (roll, pitch and yaw rates) on the Ship tab: [Roll, Pitch, Yaw](docs/RollPitchYaw.md).
5. **Test in the system**: select a station in the left panel, start Supercruise Assist (or press `Ins`).
6. **Test a jump**: select a system in the Galaxy Map, start FSD Route Assist (or press `Home`).

Language other than English: set `Language` in Settings (or `configs/AP.json`) to a file from the `locales` folder,
for example `de` or `fr`. EDAP needs this for its text recognition.

## The GUI
| Tab | Help |
|---|---|
| Main: modes, Start/Stop, live status, log | [Main](docs/Main.md) |
| Trade: trade route search | [Trade](docs/Trade.md) |
| Ship: sun pitch-up time, RPY tuning | [Roll, Pitch, Yaw](docs/RollPitchYaw.md) |
| Settings: all settings, with search and default values | [Settings](docs/Settings.md) |
| Debug/Test | [Debug/Test](docs/DebugTest.md) |
| Calibration | [Calibration](docs/Calibration.md) |
| Waypoints: waypoint and shopping list editor | [Waypoint Editor](docs/WaypointEditor.md) |
| Colonization | [Colonization Editor](docs/ColonizationEditor.md) |
| TCE | [TCE](docs/TCE.md) |
| Carrier: Fleet Carrier Autojump | [Carrier](docs/Carrier.md) |

The **Online Help** button in the app opens the matching page. How EDAP works inside: [Design](docs/Design.md).

### Hotkeys (configurable in Settings)
| Key | Action |
|---|---|
| `Home` | Start FSD Route Assist |
| `Ins` | Start Supercruise Assist |
| `Pg Up` | Start Robigo Assist |
| `End` | Stop all assists |

## Optional Additional Programs
These tools are **not** needed to run EDAP. They live in the `tools` folder and have their own requirements.

### ED-Datalogger
ED-Datalogger is a standalone logger and does not depend on EDAP. It records while you record your gameplay with
OBS:
- key presses, only while Elite Dangerous has focus
- changes to `Status.json`
- new Journal lines
- NavRoute, Cargo, Market and the other companion files
- OBS sync markers, so every entry can be matched to a video frame

Each OBS recording becomes one session folder. All data stays on your PC. Such recordings are used to teach EDAP new
sequences.

```sh
cd tools\ed-datalogger
pip install -r requirements.txt
python datalogger.py --obs-password YOUR_PASSWORD
```
Enable the OBS WebSocket server first: *Tools → WebSocket Server Settings*, port 4455. Without OBS, use
`python datalogger.py --manual` (Ctrl+C stops it). More details are in the
[ED-Datalogger README](tools/ed-datalogger/README.md), which is in German.

## Required key bindings
Assign a key to each of these in Elite Dangerous (OPTIONS > CONTROLS), then restart EDAP so that it reads them. EDAP
reports missing bindings at the start and in `autopilot.log`.

| Binding                | Name                         | Location under OPTIONS > CONTROLS            | Example   |
|------------------------|------------------------------|----------------------------------------------|-----------|
| UI_Up                  | UI PANEL UP                  | GENERAL CONTROLS > INTERFACE MODE            | U Arrow   |
| UI_Down                | UI PANEL DOWN                | GENERAL CONTROLS > INTERFACE MODE            | D Arrow   |
| UI_Left                | UI PANEL LEFT                | GENERAL CONTROLS > INTERFACE MODE            | L Arrow   |
| UI_Right               | UI PANEL RIGHT               | GENERAL CONTROLS > INTERFACE MODE            | R Arrow   |
| UI_Select              | UI PANEL SELECT              | GENERAL CONTROLS > INTERFACE MODE            | Space     |
| UI_Back                | UI Back                      | GENERAL CONTROLS > INTERFACE MODE            | Backspace |
| CycleNextPanel         | NEXT PANEL TAB               | GENERAL CONTROLS > INTERFACE MODE            | E         |
|                        |                              |                                              |           |
| MouseReset             | RESET MOUSE                  | SHIP CONTROLS > MOUSE CONTROLS               | ;         |
|                        |                              |                                              |           |
| YawLeftButton          | YAW LEFT                     | SHIP CONTROLS > FLIGHT ROTATION              | A         |
| YawRightButton         | YAW RIGHT                    | SHIP CONTROLS > FLIGHT ROTATION              | D         |
| RollLeftButton         | ROLL LEFT                    | SHIP CONTROLS > FLIGHT ROTATION              | Q         |
| RollRightButton        | ROLL RIGHT                   | SHIP CONTROLS > FLIGHT ROTATION              | E         |
| PitchUpButton          | PITCH UP                     | SHIP CONTROLS > FLIGHT ROTATION              | 6         |
| PitchDownButton        | PITCH DOWN                   | SHIP CONTROLS > FLIGHT ROTATION              | T         |
|                        |                              |                                              |           |
| ThrustUpButton         | THRUST UP                    | SHIP CONTROLS > FLIGHT THRUST                | R         |
|                        |                              |                                              |           |
| SetSpeedZero           | SET SPEED TO 0%              | SHIP CONTROLS > FLIGHT THROTTLE              | X         |
| SetSpeed50             | SET SPEED TO 50%             | SHIP CONTROLS > FLIGHT THROTTLE              | [         |
| SetSpeed100            | SET SPEED TO 100%            | SHIP CONTROLS > FLIGHT THROTTLE              | ]         |
|                        |                              |                                              |           |
| UseBoostJuice          | ENGINE BOOST                 | SHIP CONTROLS > FLIGHT MISCELLANEOUS         | Tab       |
| HyperSuperCombination  | TOGGLE FRAME SHIFT DRIVE     | SHIP CONTROLS > FLIGHT MISCELLANEOUS         | `         |
| Supercruise            | SUPERCRUISE                  | SHIP CONTROLS > FLIGHT MISCELLANEOUS         | K         |
|                        |                              |                                              |           |
| SelectTarget           | SELECT TARGET AHEAD          | SHIP CONTROLS > TARGETING                    | B         |
| TargetNextRouteSystem  | TARGET NEXT SYSTEM IN ROUTE  | SHIP CONTROLS > TARGETING                    | J         |
|                        |                              |                                              |           |
| PrimaryFire            | PRIMARY FIRE                 | SHIP CONTROLS > WEAPONS                      | Num *     |
| SecondaryFire          | SECONDARY FIRE               | SHIP CONTROLS > WEAPONS                      | Num -     |
| DeployHardpointToggle  | DEPLOY HARDPOINTS            | SHIP CONTROLS > WEAPONS                      | U         |
|                        |                              |                                              |           |
| DeployHeatSink         | DEPLOY HEATSINK              | SHIP CONTROLS > COOLING                      | L Alt+H   |
|                        |                              |                                              |           |
| IncreaseEnginesPower   | DIVERT POWER TO ENGINES      | SHIP CONTROLS > MISCELLANEOUS                | U Arrow   |
| IncreaseWeaponsPower   | DIVERT POWER TO WEAPONS      | SHIP CONTROLS > MISCELLANEOUS                | R Arrow   |
| IncreaseSystemsPower   | DIVERT POWER TO SYSTEMS      | SHIP CONTROLS > MISCELLANEOUS                | L Arrow   |
| LandingGearToggle      | LANDING GEAR                 | SHIP CONTROLS > MISCELLANEOUS                | D Arrow   |
|                        |                              |                                              |           |
| UIFocus                | UI FOCUS                     | SHIP CONTROLS > MODE SWITCHES                | L Shift   |
| GalaxyMapOpen          | OPEN GALAXY MAP              | SHIP CONTROLS > MODE SWITCHES                | M         |
| SystemMapOpen          | OPEN SYSTEM MAP              | SHIP CONTROLS > MODE SWITCHES                | ,         |
| ExplorationFSSEnter    | ENTER FSS MODE               | SHIP CONTROLS > MODE SWITCHES                | L Ctrl+`  |
|                        |                              |                                              |           |
| HeadLookReset          | RESET HEADLOOK               | SHIP CONTROLS > HEADLOOK MODE                | L Shift+H |
|                        |                              |                                              |           |
| ExplorationFSSQuit     | LEAVE FSS                    | SHIP CONTROLS > FULL SPECTRUM SYSTEM SCANNER | `         |

The Supercruise Assist module needs some more bindings, for example `FocusLeftPanel`. They are listed in
[Supercruise Assist](docs/SupercruiseAssist.md).

## Settings
Almost every setting is on the **Settings** tab. You can search it, a tooltip shows the default value, and changes
are active at once. All settings are stored in `configs/AP.json`, and the few that are not in the GUI can be changed
there with a text editor.

## Limitations and known issues
- **Elite must keep the focus** while an assist runs. Keys go to whichever window is active, so you cannot use the PC
  for other things at the same time.
- **Templates and screen regions** were made at 3440x1440. Other resolutions are scaled, so calibrate for your
  screen. A large field of view (Graphics > Display) makes the templates fit worse, about 10–15% on the slider
  works well.
- The **Navigation tab** must be selected in the left panel. EDAP resets it after a jump.
- **Economical routing** can put the next star behind the sun. Sunlight on the console makes the compass hard to
  read. Fastest routing works better.
- **Two stars next to each other** can overheat the ship and drop it out of supercruise.
- The **ELW scanner** looks at a fixed screen region. At other resolutions this region may need adjusting in
  `Screen_Regions.py`.

## Troubleshooting
- Read `autopilot.log` first: missing key bindings, calibration and OCR problems show up there.
- Python errors after an update: delete the `venv` folder and run `start_ed_ap.bat` again.
- Package conflicts: run `pip install pipdeptree` and then `pipdeptree`.
- `AttributeError: '_thread._local' object has no attribute 'srcdc'`: mss incompatibility, try `pip install mss==8.0.3`.

## Support and credits
- General questions about EDAP: the Discord of the EDAPGui community: https://discord.gg/HCgkfSc. The features
  added in this version (see the ChangeLog from v1.9.4) are **not** part of the original EDAPGui, so they are not
  supported there.
- EDAP is based on [EDAPGui](https://github.com/SumZer0-git/EDAPGui) by SumZer0 and its contributors, and on
  [EDAutopilot](https://github.com/skai2/EDAutopilot) by skai2. Licence: [MIT](LICENSE).
- This repository is also meant as an in-depth programming example of file-based game data, computer vision, voice
  output, win32 integration with Python, threading and Python classes.

## Warning
**Use at your own risk.** EDAP plays with your ship, your cargo and your credits. Watch it at first, and use
Solo mode for long AFK sessions.

![Settings tab](screen/Settings.png)
