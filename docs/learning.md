# Learning from previous prints

[← README](../README.md) · [Using the guard](using.md) · [The running print](running-print.md) · **Learning** · [Spools without a reading](manual-amounts.md) · [Limits](limits.md)

The AMS's reading is an estimate, and not equally good in every tray. On 2026-11-19 tray C3 read 105 g and ran dry after 84-85 g of a print: it read about 20 g when it was empty. In the same print tray B4 fell 49 g for a need of 49.1 g: that tray tracks well. A fixed reserve treats both alike. So the guard learns, per printer and tray, how far that tray's reading can be trusted.

## What is recorded

While learning is on, the guard follows a printer it has checked in the last 30 minutes, or that is printing, over the same read-only link it uses for entered amounts: it asks once, at each connection, for the full status, then reads the status reports every 3 seconds, and sends nothing else. For each job matched to a slice with a per-layer profile, it records per tray: the spool (its RFID tag when it has one), the reading before the first layer, at the start of each layer (at most 60 per print, thinned evenly), and a minute after the print finished; and how many grams the profile has that tray give over the same span, printed and purged apart. A record is used only when it is sound: the same spool throughout, a reading that never rose, no gap of ten minutes or more in following, the tray never empty, no object skipped on the printer (where its status names them), the plate kept in one slice only (sliced again with another result while the earlier slice may still be printing, which of the two the printer runs cannot be read), and the print seen to finish. A record that is not used says why, each reason once and the first ten of them. A run-dry is a tray the print is drawing on at that point (by its profile) that is reported without a spool in two looks in a row, having read 50 g or less: its last reading is recorded, with the printer's error and HMS codes at that moment, raw, to judge it by later. That reading must be the one from the look before, at most 10 seconds and one layer earlier, in a print followed without a gap: after a gap (the computer asleep, the link down) the last reading is what the tray read hours and many grams before it emptied, so the log says a run-dry was seen and nothing is learned from it. A fuller spool, or one the print was not drawing on then, was taken out: that is logged and teaches nothing. A print not sliced on this computer records no run-dry, as what it draws on and when cannot be told.

A run-dry is taken back when the same spool, by its tag, is in the tray again during that print and its reading then falls: it was lifted out and put back (a tangle), not run dry. Nothing else takes one back. A low spool without a tag that is lifted out and put back, or a low spool swapped by hand while the print draws on it, stays a run-dry at its reading, and not for its tray alone: a tray with fewer than 3 readings at empty of its own takes the printer's, so one false run-dry at 30 g counts every tray of the printer 30 g lower. `learned` lists each tray's latest run-dries, with the print and the reading; `learned --forget-dry C3` takes back the latest of C3 and leaves the rest.

With each sound whole print followed from before its first layer it also keeps a score: what the guard, as it stood before that print, forecast the tray's reading would fall by, and what it fell. With every print, whatever became of it, it keeps the lowest reading each tray was seen still feeding at.

## The model

In the reading's own grams, so that every part of it can be seen: a print of N sliced grams makes the tray's reading fall by about rho x N, plus pre before the first layer; the spool is empty when the reading reaches a. A print fits when the reading is at least rho x N + pre + a + a margin.

## What is learned

Per tray. rho, pre and the margin are taken over its prints since any change was noticed in it (see [Checked against itself](#checked-against-itself)), each print weighted 0.95 for every print since, so that one 14 prints old counts half; a over all that was seen of the tray:

| Number | What it is | Used from |
|---|---|---|
| rho | how far the reading fell for each sliced gram: each print's ratio, clipped to 0.9..1.15 (to the printer's own 5 % and 95 % quantiles once it has 20), the tray's own drawn toward the printer's as far as the trays cannot be told apart from each other (shrinkage), and the printer's drawn toward 1 as if by 50 g of prints that fell true | the first sound whole print on the printer; a tray with none takes the printer's |
| pre | the grams lost before the first layer beyond what the profile has there, drawn toward the printer's the same way | the first print followed from before its first layer |
| a | what the tray reads with its spool empty, from run-dries and spools weighed near empty (seen exactly) and from spools seen still feeding at a reading (their a lies below it), by Kaplan-Meier: the largest seen exactly while 10 spools or fewer count, and with more an estimate of the reading that one spool in ten reaches or passes (their 90th percentile: an estimate, not a bound). Once readings at empty of different spools repeat within a tray, also the 90 % bound for one more spool from their spread, where it is the larger. A spool counts once, by its largest reading at empty, however often it was weighed. A tray with fewer than 3 of its own takes the printer's, but never less than its own largest. Its own are its readings seen exactly, of which it needs one, and the spools it was seen feeding at or below the printer's figure: a spool that fed down to 45 g says nothing against a figure of 21 g | the first run-dry or weigh-in near empty |
| margin | how far the guard's own forecasts fell short of what the reading fell, per gram of print plus 20 g: the one-sided 90 % conformal bound of the scored prints, the printer's, or the tray's own once it has 9 (the larger of the two) | 9 scored prints on the printer, and only with [the measured reserve](#the-measured-reserve) turned on |

## What it changes

A tray the printer measures is counted with its reading less a, and with no more than W - (W - G) / rho while rho is below 0.99 (W the spool's full weight, G its reading: a gauge that counts too little reads more than the spool holds), never below 0 and never above its reading. A filament needs max(1, rho) x N + pre, with the largest rho and pre of the trays it could be printed from, never less than the slicer's N. The note says what was done and why: "C3 reads 105 g, counted as 85 g: it read 20 g when a spool ran dry in it on 19 Nov". An amount entered by hand is left alone. With nothing learned yet, or learning off, every check is as without it.

## The reserve

The reserve is the fixed one (see [What the results mean](using.md#the-reserve)), or more where the printer's last forecasts fell further short than that covers (from 19 scored prints on: the margin x (N + 20 g) described below, when it is the larger; the card then says the reserve is larger than the fixed one). With 9 to 18 scored prints the margin is the largest miss among them, and one small print that fell a few grams further than forecast would set the reserve of every large one: so it raises the fixed reserve only from 19 on, where one print no longer sets it. Each tray is counted with the stricter of what is described above and of 1.3.0's rules: the largest reading of its last 3 run-dries (less any that a later print showed the tray still feeding below), its rate over its last 10 prints when that is between 0.90 and 0.99, and the largest loss before the first layer of its last 5. So no answer is looser than 1.3.0's rules and the fixed reserve give: learning only makes a check stricter.

### The measured reserve

This is experimental, and off unless you turn it on: "Measure the reserve from past prints (experimental)" in the icon's settings (`measured_reserve`). 1.4.0 had it on.

With it on, the reserve stays the fixed one until the printer has 9 scored prints and readings at empty of different spools that repeat within a tray (3 spools in one tray, or 2 in each of two: their spread from spool to spool is then known), and the tray judged has one of its own. Then it is the margin x (N + 20 g), never below 5 g or 2 % of the need, and the tray is counted by the model alone, without 1.3.0's rules. It can be smaller than the fixed one: a tray that proves accurate is no longer called "tight" on 3 % of its spool. It can also be larger, where the printer's forecasts fell far short; from 19 scored prints on the larger one is used then with the setting off too, and before the measured reserve is earned (without the minimum of 5 g and 2 %, which belongs to the measured reserve in use). With the measured reserve in use on 9 to 18 scored prints, one print that fell short sets it. With the setting on, the card names the reserve its rows used: the measured one and what it rests on, one that past prints made larger than the fixed one, or the fixed one, and what the measured one still lacks. With the setting off the card has a line about the reserve only where past prints made it larger than the fixed one.

### What the measured reserve cannot see

It is off by default because it can say "enough" for a print that then runs dry, in two cases that this version does not solve. An independent review of 1.4.0 found both, by running the guard's own recorder and check against a simulated printer of the reviewer's making. It counted the answers the measured reserve loosened: "enough" where 1.3.0's rules said tight or worse.

- **Spools begin to read more at empty.** A new batch or product whose spools hold less than their tag says, or a change in the AMS's firmware, moves what a tray reads with its spool empty. The guard looks for a change in a tray in its forecast errors, and this one never shows there: the reading still falls as far per gram as before. What a tray reads at empty is learned only from run-dries and weigh-ins near empty, and old ones count as much as new ones. In the review's runs (12 seeds of 300 prints, the reading at empty going from about 0 g to 25 g at print 150), 5 of the 31 answers loosened in the 60 prints after the change ran dry (16 %); before it, none of 66. After a change of 15 g it was 3 of 43 (7 %), and after one of 40 g (5 seeds) 3 of 9. 1.3.0's rules had no failure in the runs with 15 g and 25 g. A tray that has seen 19 run-dries near 0 g counts 9 g for an empty spool after one run-dry at 25 g and 25 g after two (of the 20 run-dries that are kept, two then read 25 g: one in ten), and each of those run-dries is a print that ran out.
- **One tray unlike the others.** How far spools differ at empty is measured over all trays of the printer together. With three trays whose spools agree to 2 g and a fourth whose spools are anything from 0 to 50 g short of their tag (mixed products), the spread comes mostly from the three, and is too small for the fourth. In the review's runs (8 seeds of 300 prints), 2 of the 18 answers loosened on that tray ran dry (11 %).

With the setting off neither can loosen an answer: the reserve is never below the fixed one, and 1.3.0's rules stand. The guard's own simulation runs both cases too, with the setting off and on: see [On a simulated printer](#on-a-simulated-printer).

## Checked against itself

A tray whose learned forecasts were further from what fell than the plain sliced grams, in more of its last 10 scored prints than chance allows (a one-sided sign test, p < 0.05), has its rho and pre set aside until that is no longer so (p of 0.5 or more). A change in a tray's forecast errors (Bayesian online change-point detection, Adams and MacKay 2007: more likely than not to have begun 2 to 5 prints ago, with one odd print in twenty allowed for) starts again what those errors tell of, as when an AMS is serviced: the tray's rho and pre go back to the printer's figures and build again, and its scores, and with them the margin, are counted from the change on. One odd print, however far off, is not a change; two in a row that are off alike are. `learned` names the print it began with.

What the tray reads with its spool empty is not started again: forecast errors do not see it, so run-dries, weigh-ins and the lowest readings seen keep counting across a change, and so does the weigh-in of the spool in the tray. Only the measured reserve asks for them anew: it is earned on the scored prints and the readings at empty since the change.

## Weigh-ins

A weigh-in sets what is on a spool the printer measures against what the printer reads of it: what the scale shows and what the empty spool weighs, as for [a spool without a reading](manual-amounts.md). From then on that spool is counted with no more than it held, for as long as it stays in that tray (moved to another tray, it is counted by its reading again); a spool weighed at a quarter of its full weight or less is also a reading at empty for the tray. A weigh-in only ever counts a spool lower, or takes the place of an earlier weigh-in of the same spool. It does not lift what the tray reads at empty, and it does not move the fixed reserve.

So the card offers "Weigh C3…" only where a weigh-in can settle the check: the filament's row used [the measured reserve](#the-measured-reserve), and it would be enough, by its own need and reserve, if the spool held what it reads. That is the case where an earlier weigh-in of that spool is what keeps it short. With the settings as they come the reserve is the fixed one, and no weigh-in is offered. Nor is one offered more than once a week per tray and once a day in all, when "One line when there is enough" is off, or while a job is on the printer: the readings are moving then. One spool gives one such reading: weighed near empty twice, or weighed and then run dry, it counts once, by the largest. That shows how a scale and a gauge repeat, not how spools differ, and it is the difference between spools that the measured reserve rests on. A tray is still counted no higher than with every weigh-in and run-dry taken for itself, as 1.4.0 took them. Weighed fuller, it says what that spool holds, not what the tray reads when a spool runs out: a gauge that counts a little short goes on adding to that over the rest of the spool.

A wrong weight does harm: for a spool near empty it is kept as what the tray reads at empty, and can count every tray of the printer lower. So a weight more than 50 g from the printer's reading, either way, is not saved at the first Save: the window says both numbers and how far apart they are, and Save again takes the weight as right. `python filament_guard.py learned --forget-weigh C3` takes back the latest weigh-in of a tray and leaves the rest of what was learned (with `--printer` where two printers have a C3).

## On a simulated printer

A simulation checks this arithmetic against gauges invented for it, not against a real printer: four trays whose spools hold their tag's weight less an offset, with a gauge that falls a set amount per gram fed, and prints of 5 to 250 g or printing a spool down, through the guard's own recorder and check. Before each print a spool that reads less than the print needs is swapped, and a spool is weighed when the card asks. Each filament of each print is then answered twice on the same history: by 1.3.0's rules alone, and by the guard.

`python tests/test_simulation.py` runs it and prints the two tables below: nine scenarios, 5 seeds (1889 to 1893) of 300 prints each, once with the settings as they come and once with the measured reserve turned on. "Enough, then ran dry" counts the "enough" answers after which the print would have run out. "Fitted, but warned" is the share of the prints that would have fitted that were called tight or not enough.

With the settings as they come:

| Scenario | "Enough", then ran dry: 1.3.0's rules | the guard | Looser than 1.3.0's rules | Fitted, but warned: 1.3.0's rules | the guard |
|---|---|---|---|---|---|
| a true gauge | 0 of 1720 | 0 of 1690 | 0 of 1934 | 10.1 % | 11.7 % |
| reads 20 g at empty | 0 of 1620 | 0 of 1568 | 0 of 1903 | 8.8 % | 11.7 % |
| counts 0.97 g per gram fed | 0 of 1612 | 0 of 1588 | 0 of 1928 | 9.0 % | 10.3 % |
| spools that differ (8 g) and prints that vary (3 %) | 0 of 1718 | 0 of 1657 | 0 of 1937 | 9.9 % | 13.1 % |
| the gauge changes halfway (to 0.95) | 0 of 1681 | 0 of 1646 | 0 of 1942 | 9.0 % | 10.9 % |
| one false run-dry | 0 of 1715 | 0 of 1640 | 0 of 1950 | 11.5 % | 15.3 % |
| four trays: true, 20 g at empty, 0.97, spools that differ | 0 of 1690 | 0 of 1641 | 0 of 1959 | 9.6 % | 12.2 % |
| spools read 25 g more at empty from halfway | 0 of 1714 | 0 of 1682 | 0 of 1962 | 8.5 % | 10.2 % |
| one tray whose spools are 0 to 50 g short | 1 of 1741 | 1 of 1681 | 0 of 1967 | 9.4 % | 12.5 % |

No answer is looser than 1.3.0's rules give, in any scenario. The price is more warnings on prints that would have fitted: a tray is counted with the stricter of the guard's own estimate and 1.3.0's rules. The one "enough" that ran dry is 1.3.0's own answer too: the fourth tray read 69 g with 28 g left, on a spool 41 g short of its tag, and the fixed reserve of 30 g does not cover that before a run-dry has been seen in the tray.

With the measured reserve on:

| Scenario | Loosened to "enough" | of which ran dry | "Enough", then ran dry: 1.3.0's rules | the guard | Fitted, but warned: 1.3.0's rules | the guard | Measured reserve from print |
|---|---|---|---|---|---|---|---|
| a true gauge | 64 | 0 | 0 of 1720 | 0 of 1776 | 10.1 % | 7.2 % | 104 |
| reads 20 g at empty | 35 | 0 | 0 of 1620 | 0 of 1640 | 8.8 % | 7.7 % | 54 |
| counts 0.97 g per gram fed | 55 | 0 | 0 of 1612 | 0 of 1662 | 9.0 % | 6.2 % | 49 |
| spools that differ (8 g) and prints that vary (3 %) | 28 | 0 | 0 of 1718 | 0 of 1731 | 9.9 % | 9.2 % | 104 |
| the gauge changes halfway (to 0.95) | 29 | 0 | 0 of 1681 | 0 of 1694 | 9.0 % | 8.3 % | 104 |
| one false run-dry | 38 | 0 | 0 of 1715 | 0 of 1731 | 11.5 % | 10.6 % | 84 |
| four trays: true, 20 g at empty, 0.97, spools that differ | 42 | 0 | 0 of 1690 | 0 of 1717 | 9.6 % | 8.2 % | 72 |
| spools read 25 g more at empty from halfway | 40 | 2 | 0 of 1714 | 2 of 1746 | 8.5 % | 6.9 % | 104 |
| one tray whose spools are 0 to 50 g short | 40 | 1 | 1 of 1741 | 2 of 1761 | 9.4 % | 8.4 % | 82 |

"Loosened to enough" counts the answers the measured reserve changed: "enough" where 1.3.0's rules said tight or worse. A reserve that is too small shows there; most "enough" answers are far from empty and say nothing of it. In the first seven scenarios 291 answers were loosened and none ran dry, and fewer prints that would have fitted were warned about than by 1.3.0's rules.

The last two scenarios are the two cases described under [What the measured reserve cannot see](#what-the-measured-reserve-cannot-see), and the measured reserve fails in both here as well. Where spools read 25 g more at empty from print 151 on, 2 of the 30 answers loosened from then on ran dry; 1.3.0's rules, and the guard with the setting off, had none. In one of the two a tray read 50 g with 24 g left: it was counted as 47 g, the reserve was 5 g, and the print took 36 g. Where the fourth tray's spools are anything from 0 to 50 g short of their tag, 1 of the 11 answers loosened on that tray ran dry.

rho and pre were in use from the second or third print. What a tray reads at empty was known from the 2nd to the 63rd print (the 24th in the median run), from the first run-dry or weigh-in near empty. The bound the margin rests on existed from the 8th to the 11th print (9 scored prints); the measured reserve itself, with the setting on, from the print in the last column (the median of the 5 seeds).

The tests run a shorter form of the same: 70 prints of every scenario with the settings as they come, where no answer may be looser than 1.3.0's rules give; and 150 prints of the first seven with the measured reserve on, where at most one in ten of the loosened answers may run dry.

Two things the simulation found while 1.4.0 was written are fixed in what is described above. With only the largest of a few readings at empty, spools that differ ran dry after "enough" (3 of 755 answers with the measured reserve in use, where 1.3.0 had none). And once a reading at empty was known, a gauge that changed to count short was no longer counted lower for it (3 of 597). Those runs were made then, and are not repeated here.

## What `learned` shows

None of it has yet been confirmed on many real prints. `learned` shows, per printer and tray, the evidence behind every number: prints scored, how far the learned and the plain forecasts were off, rho with its 90 % interval (Fieller's, for a ratio of two sums), pre, what the tray reads at empty and on what, the margin and which reserve is in use, any change noticed, and what each number still needs. It also reports, never uses, rho by filament product across trays (a gauge that is off, against a filament whose density is not what the slicer assumes), and how the reading fell per gram printed and per gram purged, once prints differ enough to tell. `learned --forget` and "Forget what was learned…" in the icon's settings, which asks first, start again from nothing and keep the history as it was beside it as `learned.json.forgotten` (one copy, replaced the next time); `learned --forget C3` forgets one tray, `learned --forget-weigh C3` only that tray's latest weigh-in, and `learned --forget-dry C3` only its latest run-dry (each with `--printer` where two printers have a C3). `learned --forget --printer "Bambu Lab A1"`, with a printer and no tray, forgets that printer only, and keeps the copy the same way. `--printer` takes a printer's model, its serial, or the last four characters of its serial: two printers of one model are named with those, as on the card ("Bambu Lab H2D (…0002)"), in the headings of `learned` and where it asks which printer is meant, so `--printer 0002` names that one. A tray is named in any case of letters.

The history is the file `learned.json`. A record in it that the guard cannot read (the file cut short, edited by hand, or written by another version) is left out, and the rest is used; the log says once what was left out, and the next time the guard writes the history that record is gone from the file. If what was learned cannot be used at all, the check goes on as with learning off, and the card and the text output say so.
