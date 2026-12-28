# Contributing

## Run from source

You need Windows and Python 3.13 or later.

```powershell
pip install -r requirements-dev.txt
python filament_guard.py selftest
```

`selftest` says whether the guard can read your Bambu Studio and reach your printers. If you already use an installed guard, do not run `listen`, `watch`, `install` or `setup` from a checkout: they act on that install.

## Run the tests

From the repository root:

```powershell
python -m pytest                          # everything but the tests marked desktop
python -m pytest -m "not simulation"      # without the simulated printer
python -m pytest tests/test_learning.py   # one area
python -m pytest -m "desktop or not desktop"   # everything, as CI runs it: windows open on your screen
```

They need no printer and no Bambu Studio. CI runs all of them, those marked `desktop` too, on every pull request and on every push to `main`, on Windows.

Tests marked `windows` drive the card, the icon or the state file's named mutex, which call the Windows API. On another system they are skipped, with the reason, and the rest run.

A plain run leaves your desktop alone. Tk's windows stay withdrawn. All the same, the run looks for shown windows of the test process, every 20 ms and as each test ends, and fails on one (`quiet_desktop` in `tests/conftest.py`). A test that needs a window on the screen, or the screen's pixels, is marked `desktop`: it runs only when `-m` names `desktop` (`-m desktop` for those alone). A run that holds such a test shows the windows of every test in it, as CI does. A withdrawn window gets no `<Configure>` event, and a widget in it gets no event from `event_generate` until it has its window (`winfo_id()`).

In `.github/scripts`, `card_gallery.py`, `amount_window.py` and `packaged_card.py` show their windows on the screen: their pictures are grabs of it, with the shadow and corners Windows draws. `studio_window.py` takes no picture: it is the stand-in for Bambu Studio's window, which `packaged_run.py` opens on the screen for the guard to find. CI runs them; run them yourself only when you can leave the screen to them.

| File | Tests |
|---|---|
| `tests/test_gcode.py` | reading a sliced plate: the header, and the grams each layer takes with the purge; where slices are looked for; `check` on a file: its plates, what it cannot read, its exit codes |
| `tests/test_assessment.py` | one filament against the spools that could print it: enough, tight, two spools, colour, nozzle |
| `tests/test_running_print.py` | what the running print still needs, matched to its slice, taken off its spools |
| `tests/test_entered_amounts.py` | amounts entered by hand, counted down, and the link that follows a printer |
| `tests/test_learning.py` | learning from previous prints: the record, the model, what it changes, weigh-ins |
| `tests/test_stats.py` | the estimators learning uses, against known values |
| `tests/test_simulation.py` | the simulated printer behind the tables in [docs/learning.md](docs/learning.md) (marked `simulation`); `python tests/test_simulation.py` prints those tables, in some minutes |
| `tests/test_guard.py` | the watcher, the card and the commands, as the running guard drives them |
| `tests/test_job_matching.py`, `tests/test_job_flow.py` | which slice a running job was printed from, whatever the order of slices, sends and reports |
| `tests/test_follow_studio.py` | the listener, the guard's end with Bambu Studio, Windows' switch for its start |
| `tests/test_update.py` | installing new releases, with GitHub stood in for |
| `tests/test_guard_tag.py` | what a spool's OpenTag3D tag holds, built and read (`guard_tag`), and its amount entered |
| `tests/test_guard_reader.py` | a tag on a USB reader and in a phone's file: read, refused, written page by page, taken away in the middle |
| `tests/test_tagcard.py` | the card's Tag tab and the `tag` command, from the reader to the ledger |
| `tests/fake_reader.py` | the stand-in for Windows' smart card calls, a reader and an NTAG's memory, that those two use |
| `tests/test_state.py` | settings and the state file, with two processes writing it at once |
| `tests/helpers.py`, `tests/conftest.py` | what several files share: G-code, trays and printer statuses, and the `state` fixture |

A new test goes in the file of what it tests. A helper used by one file stays in that file.

## Code layout

| File | Holds |
|---|---|
| `filament_guard.py` | G-code (totals and grams per layer), printer status, the assessment, the watcher, the commands |
| `guard_ui.py` | the card and the icon: what they show, and their design tokens |
| `guard_draw.py` | the card's pictures (marks, meters, rings, rounded buttons and panels), painted anti-aliased for Tk; plain arithmetic, and WCAG contrast |
| `guard_ledger.py` | the prints that draw on the spools: entered amounts counted down, what the running print still needs; the link that follows a printer |
| `guard_learn.py` | learning from previous prints, per tray: the record, the model and its scores, what they change, weigh-ins, `learned` |
| `guard_tag.py` | a spool's OpenTag3D tag as bytes: the standard's fields from `opentag3d_spec.json`, the guard's own record, and its amount as an entered one; touches no reader |
| `guard_reader.py` | a tag on a USB reader, through Windows' smart card service, and in the file of a phone app; the one file that talks to a reader, with the commands it sends and where each is published |
| `guard_tagcard.py` | the card's Tag tab, its buttons and their actions, and the `tag` command |
| `guard_insights.py` | the reports of a check: purge share, spool forecast, track switch swaps, printer facts (`res['insights']`); plain functions |
| `guard_update.py` | installing new releases: the look at GitHub, the checks of the download, the exchange of the folders and the way back; the one file that reaches the internet |
| `guard_stats.py` | the estimators learning uses: shrinkage, the conformal bound, Kaplan-Meier, change points, Fieller's interval; plain arithmetic |
| `build.py`, `requirements-bundle.txt` | makes the packaged folder and its zip, from the Python and the wheels they name by SHA-256 |
| `.github/` | `tests.yml` runs the tests on Windows; `release.yml` builds the zip on every pull request, draws every window of the card (`scripts/card_gallery.py`), starts the guard from it (`scripts/packaged_run.py`, with GitHub stood in for by `scripts/stand_in_github.py`), and publishes the release when run by hand on `main` (it makes the tag) |
| `tests/` | the tests: see [Run the tests](#run-the-tests) |
| `pytest.ini` | where the tests are, and their markers |
| `docs/` | the documentation beyond the README, and its pictures |

## Conventions

- Every claim the README and the pages in `docs/` make about what the guard does is true of the code. If a change makes a claim false, change them in the same pull request.
- A comment states a constraint and why it holds. It does not say what the next line does.
- A fix comes with a test, and the test's name states the behaviour it checks.
- No new dependency without a reason, given in the pull request. The packaged zip carries every dependency, so each one adds to it.
- Settings go in `DEFAULTS` at the top of `filament_guard.py`, with their meaning beside them.

## Bug reports

A useful report holds:

- the guard's version (`VERSION` in `filament_guard.py`, or the number in the zip's name)
- the Bambu Studio version
- the printer model and its firmware version
- the output of `python filament_guard.py selftest` (with the packaged guard: `.\python.exe app\filament_guard.py selftest`, in a terminal opened in its folder)
- the lines of `%LOCALAPPDATA%\BambuFilamentGuard\guard.log` around the event

**Remove printer serial numbers and IP addresses** from everything you paste, and never post a LAN access code. The log and the output of `selftest`, `trays`, `learned` and `check --json` can hold serials and IP addresses. The log also holds project titles, print job names and file paths under the Windows user's folder, with the user name in them.

Reports from printers other than the H2D are especially welcome. The H2D is the one the guard was built on, and how other models report their spools and nozzles has not been seen.
