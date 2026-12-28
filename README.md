# Bambu Filament Guard

**Know, before you print, whether the spools on your Bambu Lab printer hold enough filament.**

[![tests](https://github.com/parthalon025/bambu-filament-guard/actions/workflows/tests.yml/badge.svg)](https://github.com/parthalon025/bambu-filament-guard/actions/workflows/tests.yml)
[![latest release](https://img.shields.io/github/v/release/parthalon025/bambu-filament-guard)](https://github.com/parthalon025/bambu-filament-guard/releases/latest)
[![licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)
![platform: Windows](https://img.shields.io/badge/platform-Windows-blue)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue)

Bambu Filament Guard is a Windows companion to Bambu Studio. Each time you slice a plate, it works out how many grams of each filament the print needs, purge and prime tower included. It asks the printer how much each spool has left, takes off what the print already running still needs, and shows the result in a card inside Bambu Studio's window, before you send the job. It also reads what the printer reports about damp filament, the nozzle and its errors, and names the tray to pick for each filament.

It does not change the project or the printer: it reads the printer's status over your local network. Its one internet connection is to GitHub, for new versions of itself, and can be turned off. The two things it does beyond reading are in [Privacy and security](#privacy-and-security).

![The guard's "Filament check" card: "Not enough filament for this print", with a red cross, plate 1 on a Bambu Lab H2D, on its Check tab. Five filaments, each with what it needs, its spool, what that spool has, a bar of the spool against the need, the result in a pill and the tray to use: blue and red not enough, green tight, white and grey enough. Under each row a note gives the spool's reading and what the print running on the printer still needs of it.](docs/card-warning.png)

*The guard's own card (its Check tab), for a plate checked while the same plate prints. After the running print, two of its filaments would not have enough, and one would be tight. The job is made up, with figures modelled on the print described in [The running print](docs/running-print.md). The card's other tabs are in [Usage](#usage).*

## Why

The AMS's remaining-filament figure is an estimate. It counts what it has fed, so its error grows as the spool empties. On 2026-11-19 a 1 kg spool reported 105 g and ran dry after 84–85 g, one gram before the end of a print that needed 85.3 g. Bambu Studio's own warning covers only the tray you pick. The guard checks every filament against every matching spool, with a reserve, and accounts for the print that is already running.

## Key features

- **Every filament, every plate.** Checks each plate as soon as it is sliced, and all the project's sliced plates again when "Send print job" opens (of more than 30, the 30 sliced last; the card says how many were left out).
- **Batch-printing aware.** A plate sliced while another prints is checked against what the spools will hold when it can start. See [The running print](docs/running-print.md).
- **AMS auto refill aware.** Two spools count together only where the printer pairs them (its backup groups), and only while AMS auto refill is on. The answer names the tray to pick for each filament: the spool with the least on it that is enough, and where two are needed, the lower one first.
- **Pre-flight checks.** Damp filament in an AMS, a nozzle of the wrong diameter or too soft for carbon- or glass-fibre filament, a nozzle temperature outside the spool's range, and the printer's active errors (HMS) with Bambu's wiki link. Nothing shows where nothing is wrong. See [Using the guard](docs/using.md).
- **Insights.** How much of a plate is purge, when each spool runs out, the filament changes that go through each inlet of a Filament Track Switch, and what the printer reports about itself.
- **Apply recommended.** Sets the recommended trays in Bambu Studio's own "Send print job" dialog and reads them back. It never presses Send. See [Apply recommended](#apply-recommended).
- **Learns each tray's accuracy.** Follows the prints and learns, per tray, how far its reading can be trusted: what it reads when a spool runs dry, and how far it falls per gram printed. As it comes, this only makes a check stricter. An experimental setting, off unless you turn it on, measures the reserve from the guard's own forecasts instead of fixing it. See [Learning from previous prints](docs/learning.md).
- **Spools without RFID.** Enter a weighed amount once, and the guard counts it down as prints use it. See [Spools without a reading](docs/manual-amounts.md). A spool can also carry an OpenTag3D sticker that holds its remaining amount: the card's Tag tab and the `tag` command read it into a tray and write it, with a USB reader or through a phone's file. Built from the published formats, and not yet tried on a reader or a tag. See [Spool tags](docs/spool-tags.md).
- **Scriptable.** `check` gives a plain-text or JSON result for any sliced file, with exit codes a script can act on. See [Commands](#commands).
- **Compares nozzle sizes.** The card's Nozzles tab ("Compare nozzles") and `compare-nozzles` slice the saved project again for each nozzle size of its printer, each from that size's own profile with your changes carried over, and show the print time and grams against your current nozzle.
- **Opens and closes with Bambu Studio.** However you open it. It stays, out of sight, for a print it is following, until that is over.
- **Keeps itself up to date.** Installs new versions while Bambu Studio is closed, goes back to the old one if a new one does not start, and has a switch to turn this off. See [Updating](#updating).
- **Local, and it never changes the printer.** Sends the printer no command that changes it, and nothing about you, your printer or your projects to the internet. See [Privacy and security](#privacy-and-security).

## Contents

- [Compatibility](#compatibility)
- [Install](#install)
- [Usage](#usage)
- [Commands](#commands)
- [Documentation](#documentation)
- [Privacy and security](#privacy-and-security)
- [Contributing](#contributing)
- [Changelog](#changelog)
- [Licence](#licence)

## Compatibility

### Requirements

- Windows 10 or 11
- Bambu Studio (not OrcaSlicer)
- The printer reachable on the local network, with its LAN access code in Bambu Studio: open the printer once on its **Device** tab there, and Bambu Studio keeps the code
- Python 3.13 or later, only when running from source

The amount on a spool is read automatically for Bambu spools with an RFID tag, in an AMS. For any other spool, you enter the amount by hand, or read it from an OpenTag3D sticker you put on it.

### Tested printers

| Printer | Sliced files | On the printer |
|---|---|---|
| H2D | Tried | Tried, with an AMS (firmware 01.04.20.00): prints run with the guard |
| A1 mini | Tried | Answered a status request in November 2026, without an AMS: it named its external spool, with no amount. No check of this version has been run against it (see [Limits](docs/limits.md)) |
| A1, P1P, P1S, X1, X1 Carbon, X1E, P2S, H2S, H2D Pro, H2C, A2L, X2D, H3C | Tried | Not tried |

**Sliced files:** for every model above, the grams per layer the guard counts from Bambu Studio 02.09.01.70 slices add up to Bambu Studio's own totals, each filament to within 0.005 g.

**On the printer:** reading the spools has been tried on the H2D only. Which nozzle an AMS feeds is decoded for the H2D, X2D and H2C. Behind a Filament Track Switch, an AMS feeds either nozzle, and its spools count for both. Where that cannot be read, a spool counts for either nozzle.

**AMS auto refill:** the guard reads whether it is on and which spools the printer goes on between ("AMS filament backup" in Bambu Studio's AMS settings). A printer that does not report its backup groups gets the guard's own match, the same product and colour both in an AMS, and the note says so.

**Spool tags:** NTAG215 and NTAG216 stickers, on an ACR122U or another PC/SC reader that can ask a tag its type. None of this has been tried on a reader or a tag: it was built from the published formats and tested against a stand-in (see [Limits](docs/limits.md)).

**Apply recommended** works with Bambu Studio 2.9 only. It was written from the source of 02.09.02 and tested against a model of the "Send print job" dialog; it has not yet been run on Bambu Studio's own dialog (see [Limits](docs/limits.md)).

A report from any other model, whether it works or not, is welcome: [Printer report](https://github.com/parthalon025/bambu-filament-guard/issues/new?template=printer_report.yml).

## Install

### Packaged (no Python needed)

1. Download `BambuFilamentGuard-<version>.zip` from the [latest release](https://github.com/parthalon025/bambu-filament-guard/releases/latest).
2. Unzip it into a folder of your own where it can stay, inside your user folder (`C:\Users\<you>\…`): the guard runs from that folder and is started from it each time you log on, so it should be one that no other account of the computer can change.
3. Open `Install.cmd`. A line says at once that it is installing, which can take a minute; a card then says what was done.
4. Slice any plate: a card should answer. If none comes, choose Self-test in the icon's menu: each of its lines says what works or what is missing.

`Uninstall.cmd` removes the Startup shortcut and stops the guard; delete the folder afterwards. `README.txt` in the folder says what Windows may ask at the first start. `python build.py` makes such a zip in `dist\`, on the Python and from the wheels the script and `requirements-bundle.txt` name.

### From source

With Python 3.13 or later:

```powershell
pip install -r requirements.txt       # paho-mqtt, pystray and Pillow
python filament_guard.py install      # start automatically, and now
```

`python filament_guard.py uninstall` removes the shortcut and stops it.

Either way, the guard opens when Bambu Studio opens and closes when it closes; a small listener, started when you log on, waits for that. Closed during a print it follows, the guard's icon goes at once and the guard itself when the print is over, or when the printer has not been heard from for ten minutes. It follows a printer while an amount is entered for it, and, with learning on, a print that it checked a plate for in the half hour before or finds already running when it starts. Its icon, a spool, is in the notification area while Bambu Studio runs. Windows 11 keeps a new icon behind the arrow of the notification area ("Show hidden icons"): drag it from there onto the taskbar to keep it in view.

Uninstalling leaves your settings, the amounts you entered, what was learned and the log in `%LOCALAPPDATA%\BambuFilamentGuard`: delete that folder as well to remove them.

### Updating

From 1.5.0 the packaged guard updates itself. It asks GitHub once a day (hourly while that fails) for a new version, checks the download, and installs it while Bambu Studio is closed; the next time you open Bambu Studio a line says which version you now have. If the new version does not start, the old one is put back and that version is not tried again. The guard stays in its folder, so keep nothing of your own there; the version before is beside it, in `<folder>.previous`. To turn this off, untick Settings, "Install updates automatically" in the icon's menu. A guard run from source is not changed: a line tells you once that a new version is out.

To update by hand, or from 1.4.0 and earlier:

1. Quit the old guard from its icon's menu, or leave it running: the new `Install.cmd` stops it. Do not run the old `Uninstall.cmd`.
2. Unzip the new version into a new folder inside your user folder and open its `Install.cmd`.
3. Delete the old folder.

If the old `Uninstall.cmd` was run first and the old copy is 1.4.0 or earlier, copy `config.json` from the old folder's `app\` into `%LOCALAPPDATA%\BambuFilamentGuard` before you open `Install.cmd`.

From source: `python filament_guard.py stop`, update the files, then `python filament_guard.py install`.

Your settings, the amounts you entered and what was learned are kept. From 1.5.0 they are in `%LOCALAPPDATA%\BambuFilamentGuard\`. Up to 1.4.0 the settings were in the guard's own folder (`app\config.json`; from source, beside the script). `Install.cmd` brings that file over when the new place has no settings yet, and says so on its card. It finds the old folder through the old copy's Startup shortcut, which the old `Uninstall.cmd` removes: that is why you must not run it first.

Do not run the `Uninstall.cmd` of a copy of 1.4.0 or earlier once the new one is installed: it removes the new copy's shortcut and stops the new guard. Delete the old folder instead. From 1.5.0, `Uninstall.cmd` removes the shortcut and stops the guard only where they are its own folder's, and names what it left alone.

## Usage

There is nothing to do beyond slicing as usual. When a plate is sliced, the guard reads from its G-code the grams each filament needs, asks the printer what is left on every spool, takes off what a running print still needs, and shows the answer as a **Filament check** card inside Bambu Studio's window, bottom right, under the slicing result.

With enough of everything the card is one line that goes away after 8 seconds:

![The one-line card: "Enough filament for this print", 5 filaments against the spools on the Bambu Lab H2D, with a Details button.](docs/card-enough.png)

When a filament falls short, or Details is pressed, it is the full card. It stays until you close it, until that plate is sliced again, or until a check finds something worse.

### Tabs

The full card has six tabs. The one you used last is the one the next card opens on, while the guard runs. Each tab's label carries a small mark: a count, or the colour of the worst level in it. A tab with nothing to say shows "Nothing to report."

| Tab | Shows |
|---|---|
| Check | The table in the picture above, with a "Use" column: the trays to pick in "Send print job", in order, and why. |
| Before you print | The pre-flight findings, worst first (danger, warning, information), each with its wiki link where there is one. |
| Spools | Every tray: amount, humidity (and how to dry it), nozzle (or "either (track switch)"), the printer's backup group, days left. |
| Insights | The plate's purge share and the filament changes behind it, the restock list, printer facts, and the swaps through a track switch. |
| Nozzles | Print time and filament for each nozzle size, once Compare nozzles has run. |
| Tag | A spool's own OpenTag3D tag: what it says beside what the tray holds and the plate needs, once one was read. See [Spool tags](docs/spool-tags.md). |

### Buttons

| Button | Does |
|---|---|
| Apply recommended | Shown when there is a recommended plan. See [Apply recommended](#apply-recommended). |
| Copy | Puts the plain-text answer on the clipboard; on the Insights tab, the restock list. |
| Check all plates | Checks all the project's plates together, as one: what "Print all plates" needs. |
| Check again | Asks the printer again for the same slice, after swapping a spool. No re-slice is needed. |
| Ignore for this plate | Shows this finding as one line from now on, and not beside "Send print job". It ends when a result changes, when a filament falls more than 5 g further short, and after 7 days. |
| Amount in A3… | For a spool the printer cannot measure: enter the grams left. See [Spools without a reading](docs/manual-amounts.md). |
| Weigh C3… | Offered when weighing that spool would settle the answer. See [Learning, weigh-ins](docs/learning.md#weigh-ins). |
| Details | On the one-line card: the full card. |

The icon's menu and settings, the exact rules for Ignore, how spools are matched and how the reserve is set are in [Using the guard](docs/using.md). A module can add its own tab or button without touching the card; the rules are in the docstring at the top of `guard_ui.py` and in [Using the guard](docs/using.md).

### Apply recommended

With "Send print job" open, Apply recommended checks the plate again and sets each filament's tray in that dialog to the recommended one. It presses the filament's box and the tray in the list that opens, then opens the list once more and reads which tray carries Bambu Studio's check mark. A filament counts as set only when the mark is on the tray asked for; one Bambu Studio set to another tray is put back. What it did not set, it names, with why, for you to pick by hand. With the dialog closed, it shows the trays to pick instead.

It takes a second or two a filament, and the tray list opens and closes while it works: leave the dialog alone until the card answers. It never presses Send or Print, sends the printer nothing and changes nothing in the project. See [Privacy and security](#privacy-and-security) for how it presses and reads.

### Results

| Result | Meaning |
|---|---|
| Enough | One matching spool holds the need plus the reserve. |
| Tight | The need fits, the reserve does not: on one spool, or across two spools AMS auto refill goes on between ("tight across two spools"). |
| Needs two spools | No single spool holds it; two spools AMS auto refill goes on between hold it and the reserve together. AMS auto refill must be on. |
| Not enough | The spools the print can draw on hold less than the need, counting only spools AMS auto refill goes on between. The note names the spools left out and their amounts, and says to turn AMS auto refill on where it is off. |
| Not loaded | No spool of that material is loaded where the print's nozzle can reach it. |
| Colour not loaded | The material is loaded, this colour of it is not. The nearest spool is named and counts for nothing. |
| Unknown | The matching spool reports no remaining amount, a print the guard could not count is drawing on it, or Bambu Studio gives the filament no weight. Shown as one line, like "enough", unless "Warn when a spool's amount is unknown" is ticked in the icon's settings. |

By default the reserve is the larger of 10 % of the need and 3 % of a spool's full weight (30 g on a 1 kg spool); both are settings. Matching and the reserve are explained in [Using the guard](docs/using.md).

## Commands

```powershell
python filament_guard.py status       # running? where is the log?
python filament_guard.py check        # the newest slice of the running Bambu Studio, as text
python filament_guard.py check FILE.gcode.3mf --times 9   # nine prints of a sliced file
python filament_guard.py compare-nozzles FILE.3mf   # print time and grams of a saved project with each nozzle size
python filament_guard.py check FILE.gcode.3mf --all       # only all its plates together, as one ("Print all plates")
python filament_guard.py trays        # the spools each printer reports
python filament_guard.py learned      # what was learned from previous prints, per tray; --forget [TRAY] starts again,
                                      # --forget-weigh TRAY / --forget-dry TRAY take back that tray's latest weigh-in / run-dry
python filament_guard.py tag read     # a spool's OpenTag3D tag on a USB reader; --into A3 enters its amount for that tray
python filament_guard.py tag write --from A3   # that tray's amount onto the tag; also --grams N, --prints, --dried, --again
python filament_guard.py tag file SPOOL.bin    # the same with a phone app's copy of the tag; a change goes to --save FILE
python filament_guard.py selftest     # can the guard read this Bambu Studio and reach the printers?
python filament_guard.py uninstall    # remove the shortcut and stop
```

With the packaged guard there is no `python` command and the scripts are in `app\`: open a terminal in the guard's folder and write `.\python.exe app\filament_guard.py` where this page and the documentation write `python filament_guard.py`, as in `.\python.exe app\filament_guard.py selftest`.

`check` exits with a code a script can gate on. `--json` prints the full answer; `--popup` also shows the card. For a file with several plates it answers for each plate and then for all plates together, which is what "Print all plates" needs; `--all` gives only the last of them. The exit code is 2 when any of those answers is "not enough" or "not loaded", otherwise 3 when any could not be checked, otherwise the worst of them. When there is nothing to answer for (no slice, a file that cannot be read, an error inside the check), it prints one line that says why, as `{"error": "…"}` with `--json`, and exits with 3.

With `--json`, read each answer's `error` first: it is `null` for an answer that was checked, and the reason for one that could not be. `worst` is the worst result among the answer's filaments: `OK`, `UNKNOWN`, `TIGHT`, `SPLIT`, `SHORT`, `MISSING` or `COLOUR`. An answer with an error never carries `OK` there: its `worst` is `UNKNOWN`. The other parts of an answer:

| Part | Holds |
|---|---|
| `rows` | One result per filament, with its spools. |
| `plan` | The tray to pick for each filament that has one (`slot`, `tray`); each row's `use` says why. |
| `preflight` | The pre-flight findings: level, title, detail, wiki link. |
| `insights` | The plate's purge, when each spool runs out (`restock`), the swaps through a track switch, and what the printer reports about itself (`facts`). |

| Exit code | Meaning |
|---|---|
| 0 | Enough |
| 1 | Tight, two spools needed, or amount unknown |
| 2 | Not enough, or the material or colour is not loaded |
| 3 | Could not be checked: no slice, a file or a printer that cannot be read, or a command line that was not understood (a mistyped option, `--times` below 1) |

Of several answers, 2 comes before 3: a script that stops on 2 stops for a plate that is not enough, whatever else in the file could not be checked.

`compare-nozzles` slices a saved project again with Bambu Studio's own command-line slicer, once for each nozzle size Bambu Studio has a profile for on the project's printer (0.2, 0.4, 0.6 and 0.8 on the X1 Carbon and the H2D), and prints the print time and grams of each, with the change against the current nozzle. Without FILE it compares the project of the newest slice, and that slice's plate; `--plate N` names another, `--json` prints the rows. It exits with 0 when a size was compared and 3 when none could be. How each size is sliced is in [Using the guard](docs/using.md#comparing-nozzle-sizes).

`tag read`, `tag write` and `tag file` print the tag as it is at the end, as JSON with `--json`, and exit with 0 when all that was asked is done and with 3, and one line of why, when it is not. Their options are in [Spool tags](docs/spool-tags.md#from-the-command-line).

> [!TIP]
> **After a Bambu Studio update**, run `selftest` (or Self-test in the icon's menu). When Bambu Studio writes a slice the guard cannot read, a card says so once for that version, the icon goes grey until a slice reads again, and every such file is in the log.

**Log, state and settings** are in `%LOCALAPPDATA%\BambuFilamentGuard\`, with the grams per layer of the last 30 slices in `profiles\`, what was learned in `learned.json` and the settings in `config.json`.

## Documentation

| Page | What it covers |
|---|---|
| [Using the guard](docs/using.md) | How it works step by step, the card, its tabs and buttons, Apply recommended, the icon and its settings, what the results mean, the reserve, the pre-flight checks |
| [The running print](docs/running-print.md) | How the print on the printer is counted before a new plate is checked |
| [Learning from previous prints](docs/learning.md) | What is recorded, the model, what is learned and what it changes, the experimental measured reserve and what it cannot see, weigh-ins, the simulation |
| [Spools without a reading](docs/manual-amounts.md) | Entering the amount of a spool the printer cannot measure, and how it is counted down |
| [Spool tags](docs/spool-tags.md) | The OpenTag3D sticker that holds a spool's remaining amount: what goes on it, reading and writing it with a USB reader or a phone, what the guard does with it, what it will not do |
| [Limits](docs/limits.md) | What the guard cannot read or does not yet know, and what it does in each case |

## Privacy and security

- **Internet: GitHub, for updates, and nothing else.** Once a day the guard asks GitHub whether there is a new version. It sends nothing about you, your printer or your projects. "Install updates automatically" in the icon's settings turns it off, and the guard then makes no internet connection.
- **The printer is only read.** It sends the printer no command that changes it: no print, pause, stop, temperature or motion command, and no drying cycle. The LAN access code is read from Bambu Studio's configuration each time and goes only to the address the guard holds for the printer: the one you name in `config.json`, or a local one the printer's announcement names. Announcements are not authenticated, and a device on your own network can answer in the printer's place.
- **Apply recommended presses buttons in Bambu Studio's window.** In the "Send print job" dialog it posts a click to each filament's box and to the tray you are shown, and reads colours and check marks from small areas of that dialog on the screen. It never presses Send or Print, and it sends the printer nothing.
- **Spool tags can be written, OpenTag3D stickers only.** On a USB reader, or in a file for your phone, the guard writes OpenTag3D tags, the stickers you put on a spool yourself, and only when you press a button or give a command for it. It never writes to a Bambu spool's own RFID tag (Bambu signs those, and the AMS rejects a changed one), locks no tag and sets no password, and writes nothing to the printer. The tag layout ships with the guard and is not fetched.

What the guard reads, sends and keeps, and how to report a vulnerability, is in [SECURITY.md](SECURITY.md).

## Contributing

How to run the tests, the conventions a change follows, the layout of the code and what a useful report holds are in [CONTRIBUTING.md](CONTRIBUTING.md). Bugs: [open an issue](https://github.com/parthalon025/bambu-filament-guard/issues/new/choose).

## Changelog

What each version changed is in [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT: see [LICENSE](LICENSE). The packaged zip also holds Python, Tcl/Tk, paho-mqtt, pystray (LGPL-3.0), Pillow and six, each under its own licence. Those are in the zip: `LICENSE.txt` (Python), `tcl\tk8.6\license.terms` (Tcl/Tk) and the `dist-info` folders in `Lib\site-packages`.
