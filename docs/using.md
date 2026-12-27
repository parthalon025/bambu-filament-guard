# Using the guard

[← README](../README.md) · **Using the guard** · [The running print](running-print.md) · [Learning](learning.md) · [Spools without a reading](manual-amounts.md) · [Spool tags](spool-tags.md) · [Limits](limits.md)

What the guard does from the moment a plate is sliced, what its card and icon show, and what each result means.

- [How it works](#how-it-works)
- [The card](#the-card)
- [Apply recommended, in "Send print job"](#apply-recommended-in-send-print-job)
- [The icon and its settings](#the-icon-and-its-settings)
- [Comparing nozzle sizes](#comparing-nozzle-sizes)
- [What the results mean](#what-the-results-mean)
- [Before you print](#before-you-print)

## How it works

Bambu Studio has no plugin interface (v02.09.01.70: the `plugins` folder holds its network libraries only), so the guard runs beside it:

1. Bambu Studio writes the G-code of each plate it slices to `bamboo_model\<day>\<time>#<pid>#<id>\Metadata\.<pid>.<n>.gcode` in its temp folder: the one Windows gives it, `%TMP%`, else `%TEMP%`. The guard watches that folder. It looks under the folder Windows names, under `%TMP%` and under `%TEMP%`, which are not always the same folder, and in Bambu Studio's own data folder, where Bambu Studio writes when the temp drive is nearly full.
2. From the G-code it reads the grams each filament needs (purge and prime tower included), and its material, colour, product and nozzle.
3. It asks the printer the plate was sliced for what is left on every spool (read-only status over the LAN). When the printer is running a print, it first takes off each spool what that print still needs from it: the answer is for the moment the new print could start. See [The running print](running-print.md).
4. The answer appears as a "Filament check" card inside Bambu Studio's window, bottom right, under the slicing result. With enough of everything it is one line that goes away after 8 seconds; when a filament falls short it is the full table, and it stays until you close it, until that plate is sliced again in that Bambu Studio, or until a check finds something worse. Another plate's fine answer, or another Bambu Studio's, does not take its place, and shows no line while the warning stands. Another plate's warning that is no worse waits: it shows, in its latest answer, when the standing card has gone, because its plate was sliced again and is fine or because you closed it. A card of the guard's own that is no answer (the self-test's, "This setting was not kept", "Filament is not being checked") does not end a warning either: the warning shows again when that card has gone.
5. When "Send print job" opens, the guard checks every sliced plate of the project again, all against one reading of the printer. The worst answer that is a warning shows beside that dialog, and names its plate (its number in its project and its name, "plate 5 (140mm)"; when the guard cannot read those, by what the plate holds, such as "PLA + PETG plate": never by the count of Bambu Studio's temporary files): a finding you ignored, or a result you asked not to be warned of, does not stand in for another plate's warning. A plate that could not be checked (the check is tried once more first) is not taken for a fine one, nor is a plate whose G-code cannot be read or is still being written: with no warning on any plate, its "could not be checked" card shows. When the dialog has closed before the check ends (it takes a second or three), a warning found shows in the corner, as after a slice. Of a project with more than 30 sliced plates the 30 sliced last are checked: the card says how many older ones were not, and with nothing else to warn of a card says that alone.

The card belongs to Bambu Studio's window: it is above that window and no other, moves and minimises with it, follows its dark or light mode, and never takes the keyboard. It is still drawn by the guard, which must be running. On Windows 11 it has round corners, a border and the system's shadow, and fades in; on Windows 10 it is square, with a one-pixel border.

## The card

With enough of everything the card is one line:

![The one-line card: "Enough filament for this print", 5 filaments against the spools on the Bambu Lab H2D, with a Details button.](card-enough.png)

A check takes a second or three, because the guard asks the printer each time. While one runs that you are waiting for (a plate you just sliced, or one you asked for from the icon) the card says so at once in one line, "Checking the spools on the Bambu Lab H2D…", and the answer takes its place.

![The one-line card while a check runs: "Checking the spools on the Bambu Lab H2D…".](card-checking.png)

For a new slice the line does not cover a full card that is still open; asked for from the icon, it takes the place of any card, as its answer will. Beside "Send print job" nothing shows until there is a warning.

The first time after you log on that Bambu Studio opens, the guard shows one line, "Bambu Filament Guard 1.5.1 is watching for sliced plates", which goes away by itself; after `Install.cmd` the install card says it instead. A one-line card that comes while Bambu Studio is minimised waits for its window, and its seconds count from when it shows. With "One line when there is enough" turned off, quiet was asked for: a new slice shows no "Checking…" line, and the guard no start line.

Every card opens with its answer in a tinted band: a mark whose shape says the result as well as its colour does (a check for enough, a warning sign for tight or two spools, a cross for not enough or not loaded, an "i" for unknown or not checked), the headline, and under it the project, plate, printer and print time. A check under way has a turning ring in the mark's place. The words on the card, in both modes, meet the WCAG AA contrast for text (4.5 to 1), and its marks and bars the one for graphics (3 to 1); a test holds them to it. Distances and pictures follow Windows' display scale, so the card is as sharp at 150 % as at 100 %.

The full card has four tabs of its own, and two more: Nozzles, from the nozzle comparison, and Tag, for a spool's own tag. The last one you used is the one the next card opens on, for as long as the guard runs. Each tab's label carries a small mark: a count, or a tick, in a pill of the colour of the worst level in it. A tab with nothing to say shows "Nothing to report."

| Tab | Shows |
|---|---|
| Check | The table above: for each filament its colour, what it needs, its spool and what that has, a bar of the spool against the need, and the result in a pill. On the bar the need is in the result's colour, what it needs beyond the spool is paler, and a tick marks where the reserve starts. A "Use" column gives the trays to pick in "Send print job", in order, and why. |
| Before you print | The pre-flight findings, worst first (danger, warning, information), each on a panel with its level's mark and its wiki link where there is one. The mark on the tab is the worst level. |
| Spools | Each AMS unit on a panel, with its humidity (and how to dry it) and the nozzle it feeds (or "either (track switch)"), and its four trays as the AMS shows them: a ring as full as the spool around its colour, with the amount and the days left; an empty tray is a bare ring. Under them, the printer's backup groups. |
| Insights | The plate's purge share as a bar, and the pairs behind it; the restock list, each spool with a bar of its days left (amber within a week); printer facts with their level's mark; and the nozzle swaps through a track switch. |
| Nozzles | The print time and filament of each nozzle size, once "Compare nozzles" has run: see [Comparing nozzle sizes](#comparing-nozzle-sizes). The mark is the number of sizes compared, "…" while the comparison runs. |
| Tag | A spool's own OpenTag3D tag: what it says, beside what the guard counts in the tray and what the plate needs, with buttons to read it into a tray and to write to it. One line while no tag was read. The mark is the number of prints not yet on the tag, or "!" where the tag and the printer's reading differ, a write was cut short, or the amount is in doubt. See [Spool tags](spool-tags.md). |

"Apply recommended" is the one button filled with Bambu Studio's green; the others are outlined. A button lights up under the mouse; after "Check again" it reads "Checking…" and does nothing more until the answer comes.

| Button | Does |
|---|---|
| Apply recommended | Shown when there is a recommended plan. It checks the plate again, and takes the advice: with "Send print job" open it puts the recommended trays into that dialog and says what went in and what did not; otherwise it shows the trays to pick. It never presses Send, sends the printer nothing, and notes in the state file that the advice was taken. |
| Copy | The plain-text answer on the clipboard; on the Insights tab, the restock list. |
| Check all plates | Checks all the project's sliced plates together, as one: what "Print all plates" needs, and what `check --all` answers. |
| Compare nozzles | On the Nozzles tab, for a plate of a saved project. Slices the saved project again for each nozzle size, in the background, and shows the table on the tab. |
| Read tag, Open tag file…, Write prints to tag, Finish the write, Note a drying, Correct… | On the Tag tab, each where it can do something: see [Spool tags](spool-tags.md#on-the-card). |
| Check again | Asks the printer again, for the same slice: after swapping a spool, no re-slice is needed. |
| Ignore for this plate | This finding, on this plate of the project, shows as one line from now on, and not beside "Send print job". It ends, and the full card shows again, when a filament's result changes or the plate uses other filaments; when a filament falls more than 5 g further short than it was when you ignored it, whether of the spools AMS auto refill goes on between (with auto refill off, the fullest spool alone) or of all its spools (filaments that share a spool are measured by what they need together); after 7 days; and with "Stop ignoring" on the full card (Details). Another plate of the project is not covered. The guard tells a plate by the number Bambu Studio gives its sliced file, which another plate of the project can have after Bambu Studio is started again: so the ignore also ends when the plate's layer count is another, or a filament's sliced amount is more than 5 g from what it was. A plate you change that much and slice again is asked about once more. A project that was never saved has no name of its own: there the ignore holds for the folder Bambu Studio keeps that project's slices in, and reaches no other unsaved project. |
| Amount in A3… | For a spool the printer cannot measure: enter the grams left. See [Spools without a reading](manual-amounts.md). |
| Weigh C3… | Offered when weighing that spool would settle the answer: enter the grams on it. See [Learning, weigh-ins](learning.md#weigh-ins). |
| Details | On the one-line card: the full table. |

### Adding a tab or a button

A module adds its own tab and button without touching the card: `guard_ui.register_tab(key, label, build, badge, order)`, `guard_ui.register_button(key, label, action_name, show_when, tab)` and `filament_guard.register_action(name, fn)`, and its name in `guard_ui.EXTENSIONS`, which are imported once at the first full card. The card's own tabs and buttons are registered the same way. A tab draws with the card's own helpers, so that it looks like the others: `card.section`, `card.pill`, `card.meter`, `card.swatch`, `card.mark`, `card.bar` and `card.panel`, in the colours, sizes and type of the card's tokens. The signatures are in the docstring at the top of [`guard_ui.py`](../guard_ui.py).

## Apply recommended, in "Send print job"

With "Send print job" open, "Apply recommended" sets each filament's tray in that dialog to the one the guard recommends, as you would by hand: it presses the filament's box, presses the tray in the list that opens, then opens the list once more and reads which tray has Bambu Studio's check mark. A filament counts as set only when the check mark is on the tray asked for. When Bambu Studio took another tray, the guard puts the filament back on the tray it was on. What it did not set, it names, with why, for you to pick: "Set B2 for filament 1; pick C1 for filament 2 yourself (C1 is greyed out in the tray list: Bambu Studio does not offer it for this filament)."

It takes a second or two a filament, and the tray list opens and closes while it works: leave the dialog alone until the card answers. The pointer does not move. The presses go to the box's and the tray's own windows and to no other, so none can land on Send.

It never presses Send or Print, sends the printer nothing, changes nothing in the project, and touches no other setting of the dialog. A filament it was not asked to set, or whose tray it cannot confirm, is left as it was. It sets nothing, and says why, when the dialog is not open; when the dialog's filaments are not those of the plate the card checked (it compares their number and colours: another plate is chosen there, most likely); and when Bambu Studio is not 2.9, the version whose dialog it was written from. It leaves a filament to you when it cannot see which tray that filament is on now (it could not put it back), when the tray is an external spool, when the list greys the tray out for that filament, and when it cannot tell the tray from the others in the list. See [Limits](limits.md).

`python guard_send.py` prints what the guard reads in the open dialog, and in a tray list you opened by hand, without pressing anything. `python guard_send.py 1=C1 2=B2` checks the newest slice against the printer, then sets those trays.

## The icon and its settings

Its colour and tooltip are the last result, with its project and plate; while a warning's card stands they stay that warning's; while a warning still waits to be shown the icon is never green; and while checks are paused the icon is grey and says so, whatever you check from its menu meanwhile. It is grey as well, and says "Filament is not being checked", from when Bambu Studio writes a slice the guard cannot read until a slice reads again. A click checks the plate the tooltip names again ("Check last plate again" in the menu): the printer is asked anew, and the fresh answer shows as a full card. Before there is a result, it checks the newest slice. A click while that check runs shows the "Checking…" line again and starts no second check. A full card made from an answer more than a minute old, as after "Stop ignoring" on a card that has stood for a while, says when the printer reported the spools, in place of "now". The menu: check the newest slice now, pause, self-test, the log, and the settings:

- One line when there is enough (`ok_seconds`)
- Warn when a colour is not loaded / when a spool's amount is unknown (`popup_on`: the results that open the full card. "Not enough" and "not loaded" open it whatever that list holds, and one such filament is enough, whatever the others are.)
- Check again at "Send print job" (`at_send`)
- Reserve: 2, 3 or 5 % of the full spool (`spool_reserve_pct`)
- Learn from prints, tray by tray (`learn`, on; see [Learning](learning.md))
- Measure the reserve from past prints (experimental) (`measured_reserve`, off; see [Learning, the measured reserve](learning.md#the-measured-reserve) before turning it on)
- Start automatically (ticked when the Startup shortcut starts this copy and is not switched off in Task Manager, Startup apps; turned on, it switches that on too; turned off, the guard no longer opens with Bambu Studio from its next start, and it removes the Startup shortcut only when that is this copy's own; one that starts another copy of the guard, in another folder, is left alone, and a card says so)
- Install updates automatically (`auto_update`, on; see [Updating](../README.md#updating)). Off, the guard makes no internet connection
- Forget what was learned…: asks first, on a card with "Forget" and "Keep". Learning then starts again from nothing; what was learned is kept beside it as `learned.json.forgotten`, one copy, replaced the next time something is forgotten (see [Learning](learning.md))

Settings are saved to `config.json` in `%LOCALAPPDATA%\BambuFilamentGuard\`, beside the log and the state, so an update into a new folder keeps them. The file holds only what was changed. Up to 1.4.0 it was beside the script (`app\config.json` in the packaged folder): with no settings in the new place yet, the guard brings that file over when it finds it beside its own script, and `Install.cmd` from the folder of the copy installed before (see [Updating](../README.md#updating)). The keys, their defaults and their meaning are `DEFAULTS` at the top of [`filament_guard.py`](../filament_guard.py). When the file cannot be written (the disk full, the file held by another program), a setting you change is in force until the guard stops, and a card says that it was not kept. Turning updates off is the exception: it is noted in `update.json` as well and holds until you turn them on again; where neither file can be written, the card says what holds: updates stay on, or, while `config.json` cannot be read, are off only until it can be.

The file can be written by hand; the guard reads it when it starts, so a change made while it runs takes effect at its next start: close Bambu Studio and open it again. (Quit in the icon's menu ends the guard until Bambu Studio is next opened.) A setting changed from the menu meanwhile is set in the file as it then is: the rest of what you wrote stays. When the file as you left it cannot be read (a comma too many), nothing is saved over it: the setting is in force until the guard stops (updates turned off are noted in `update.json` and stay off until you turn them on again), and a card says that it was not kept and where in the file reading stopped. The amount window still stores the amount; the empty spool's weight alone is not kept, and the log says so. Every value is checked. One the guard cannot use (a number in quotes, `"false"` in quotes where `false` belongs, a name in `popup_on` that is no result) is not used: that setting alone stays at its default, and a card when the guard starts and the self-test say which, until the setting is changed from the menu. They also name a key that is no setting (`margin_pc` for `margin_pct`): it is not used. A file the guard cannot read at all (a comma too many, an encoding other than UTF-8) leaves every setting at its default, and the same card says "config.json cannot be read", with the place where reading stopped; the guard does not change such a file. A printer that does not announce itself on your network can be given its address there, by its serial number:

```json
{"printers": {"<serial>": {"ip": "192.168.1.50"}}}
```

The address as plain text, `{"printers": {"<serial>": "192.168.1.50"}}`, is read as well, and the serial number in capitals or small letters. An address under a serial number that is no printer's in Bambu Studio is not used: the card at the start and the self-test say so. The guard finds a printer by listening for what the printer announces on the local network (UDP ports 2021 and 1990). When a card says that a printer is not announcing itself although it is on, Windows Firewall may be keeping those announcements from the guard: allow the guard (`pythonw.exe`) on private networks, or give the address as above. An announcement is taken only when it names a local address: a printer with a public address must be named in `config.json`. Any device on the network can send such an announcement; with the address in `config.json` the guard does not listen for that printer at all (see [SECURITY.md](../SECURITY.md)).

## Comparing nozzle sizes

The card's Nozzles tab and `compare-nozzles [FILE]` answer whether another nozzle size would make a print faster or slower, and use more or less filament, and by how much. It slices the saved project again with Bambu Studio's own command-line slicer (`bambu-studio.exe`, of the installed Bambu Studio), once for each nozzle size Bambu Studio has a profile for on the project's printer: 0.2, 0.4, 0.6 and 0.8 on the X1 Carbon and the H2D. On a two-nozzle printer both nozzles are changed to the compared size. It never runs by itself, and it changes nothing in the project.

On the card, "Compare nozzles" (on the Nozzles tab) compares the plate the card shows, from the project Bambu Studio has open, as last saved. It runs in the background: the tab says "Comparing the nozzle sizes…", a check of a new slice does not wait for it, and the table shows on the tab when it is done; on another tab meanwhile, the Nozzles tab's mark turns from "…" into the number of sizes compared. A project that was never saved cannot be compared, and the tab says so. On the command line, without FILE, the project of the newest slice is compared, and that slice's plate, by its number in the project. When the guard cannot tell which plate of the project that is, it says so and compares none: name it with `--plate`.

Each size is sliced from that size's own profiles: the printer profile, the print profile that printer profile names as its standard (`0.30mm Standard @BBL X1C 0.6 nozzle` for the X1 Carbon's 0.6), and for each filament the profile of the same filament made for that nozzle. The settings you changed in the project's print profile (infill, supports, walls, and so on: Bambu Studio lists them in the project) are put back, except the ones that go with the nozzle: layer height, first layer height and every line width come from the size's profile, so that a bigger nozzle is not judged with a smaller nozzle's lines. The current nozzle is sliced the same way. The project as it is, with nothing changed, is sliced once more and shows as "as saved": that is the print you would send now.

| Column | Shows |
|---|---|
| nozzle | The size; "now" marks the current one, which the changes are measured against. |
| layer | The layer height that size was sliced with. |
| time | Bambu Studio's estimate of the print time. |
| filament | The grams of all filaments together, and of each where there are several. |
| change | Against the current nozzle: the time and the grams, each also in percent. |
| spools | Each size's grams against the spools loaded now, as a check judges them ("enough", "tight", "NOT ENOUGH"…): a bigger nozzle can run a spool dry where the current one would not. The printer is asked once. |

A size Bambu Studio has no profile for, for the printer or for one of the project's filaments (TPU has none for a 0.2 nozzle), is left out, and the line under the table names it and why. A size whose slice fails shows why on its own row; the others still show. What each slice's G-code says it was sliced with (nozzle, layer height, line width) is checked against what was given, and a slice that did not take its settings shows as not sliced: given only the 0.6 profile's name, Bambu Studio keeps the project's 0.4 mm lines and layers under the 0.6 profile's speeds, and such a slice read 8 h 51 m where the right one reads 6 h 40 m.

A slice takes seconds for a small plate and minutes for a large one, longer on a 0.2 nozzle. Bambu Studio's command line leaves each slice's project unpacked in a folder of its own under `%TEMP%\bamboo_model` (1.4 MB for a shoe rack); the comparison takes its own folders away, and never one of a Bambu Studio window. A bigger nozzle is not always faster: Bambu's standard profiles for a 0.6 nozzle on a standard hotend keep the 0.4's flow limit (21 mm³/s for PLA Basic on the X1 Carbon) and lower the speeds, so on a shoe rack printed with 5 % infill the 0.6 took 2 % longer and 26 % more filament than the 0.4. The hotend type is the project's own: with a high-flow hotend set in the project the same 0.6 slice took 21 % less time. `--json` prints every row, with the lines of each slice's G-code that show what it was sliced with.

## What the results mean

| Result | Meaning |
|---|---|
| Enough | One matching spool holds the need plus the reserve. |
| Tight | One spool holds the need, without the reserve. Or no single spool holds it, and two spools AMS auto refill goes on between hold the need together, without the reserve: "tight across two spools". |
| Needs two spools | No single spool holds it; two spools AMS auto refill goes on between hold it and the reserve together. Those are spools the printer pairs (its backup groups); a printer that does not report its groups gets the guard's guess, the same product and colour both in an AMS, and the note says so. AMS auto refill must be on. |
| Not enough | The matching spools together hold less than the need, or hold it only with a spool AMS auto refill does not go on to (another product or shade, the external spool, a spool the printer does not pair with them): the note names those and their amounts. Also two spools that hold it together while AMS auto refill is off: the note says to turn it on, or to load a fuller spool. |
| Not loaded | No spool of that material is loaded where the print's nozzle can reach it. |
| Colour not loaded | The material is loaded, this colour of it is not. The nearest spool is named and counts for nothing. |
| Unknown | The matching spool reports no remaining amount, or a print the guard could not count is drawing on it, or Bambu Studio gives no weight to the filament, or to one that can print from the same spool (a profile with density 0). Shown as one line, like "enough", unless "Warn when a spool's amount is unknown" is ticked in the icon's settings. |

A spool matches a filament when it is the same material, on the nozzle that prints it, in the project's colour. While a spool of the project's own product is loaded, only that product counts: a spool of similar colour but another product is named in the note and not counted. When none is loaded, a spool of another product counts, because you can pick it at "Send print job", and the note names it whatever the result, "enough" included: "B3 is PLA Silk+, another product than the project's Bambu PLA Basic".

### Two spools, and the tray to pick

Whether AMS auto refill is on, and which spools it goes on between when one runs out, the guard reads from the printer: in Bambu Studio that setting is "AMS filament backup", in the AMS settings, and the spools it pairs are its backup groups. Two spools count together only where the printer pairs them, and only while auto refill is on; with it off, a filament that needs two spools is "not enough". The reserve is asked of their total as of one spool, so 1 g over the need across two spools is "tight across two spools", not "needs two spools". A printer that does not report its groups (older firmware) gets the guard's own match, the same product and colour both in an AMS, and the note says that is a guess.

For each filament that has enough, the answer names the tray to pick at "Send print job": the spool with the least on it that holds the need and the reserve, so that near-empty spools get used up and the full ones keep for larger prints; where one spool holds only the need, the fullest; where two are needed, the lower one first, which the AMS empties before it goes on to the fuller one. `check` lists them last ("trays to pick: filament 1 B4, then C2; filament 3 B3"), and `--json` has them as `plan`, with each row's `use` and why.

### The reserve

The AMS's figure is an estimate: it counts what it has fed, so its error grows as the spool empties. On 2026-11-19 a 1 kg spool reported at 105 g ran dry after 84-85 g, one gram before the end of a print that needed 85.3 g. So "enough" asks for the need plus the larger of 10 % of the need (`margin_pct`) and 3 % of a spool's full weight (`spool_reserve_pct`: 30 g on a 1 kg spool). The spool is the largest of those the filament could be printed from, whichever of them is the fullest: with a 250 g and a 1 kg spool of one filament loaded, the 3 % is 30 g. A spool whose full weight the printer does not report counts as a 1 kg spool here, and so does a spool whose amount you entered by hand, unless you entered more than 1 kg: that amount rests on a kitchen scale and a typed empty-spool weight. Below the reserve the result is "tight", and the full card shows. An experimental setting, off unless you turn it on, measures the reserve from the guard's own past forecasts instead (see [Learning, the measured reserve](learning.md#the-measured-reserve)).

## Before you print

Beside "is there enough", the guard reads what the printer already reports and lists what a print could fail on. It shows nothing when nothing is wrong, and nothing where the printer does not say.

| Finding | Level | When |
| --- | --- | --- |
| Damp filament | warning | A moisture-sensitive filament (PETG, PA, PC, TPU, PVA, PET-CF, PA-CF and the like) that this print could use sits in an AMS at or above `humidity_warn_pct` (30 %). Where the AMS reports only its 1-5 level (5 is driest), level `humidity_warn_level` (2) or lower. The spool's own drying temperature and time are given when it has them. |
| Nozzle diameter | danger | The slice's nozzle diameter differs from the nozzle fitted, for each nozzle the print uses. |
| Abrasive filament | danger | Carbon- or glass-fibre filament (CF, GF) on a nozzle that is not hardened. Hardened steel and tungsten carbide count as hardened; a nozzle whose type the printer does not report is not judged. |
| Temperature | warning | The slice's nozzle temperature is outside the `nozzle_temp_min` to `nozzle_temp_max` of a spool the filament could be printed from. |
| Printer errors | by their level | Each active HMS error: fatal and serious are danger, common a warning, with its code and the link to Bambu's wiki. The AMS's come first. |

The two thresholds are in `config.json` like the others. The guard only reads the printer: it never starts a drying cycle, so drying is yours to start. The codes and types are read as Bambu Studio reads them.
