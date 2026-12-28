# Spool tags the guard can write

[← README](../README.md) · [Using the guard](using.md) · [Spools without a reading](manual-amounts.md) · **Spool tags** · [Limits](limits.md)

> **Not yet tried on a reader.** All of this was built from the published formats and tested against a stand-in of a reader and of a tag's memory. No real reader, tag or phone has been used with it. If you have one, [say how it went](https://github.com/parthalon025/bambu-filament-guard/issues/new/choose).

The guard reads how much is left on a Bambu spool from the spool's own RFID tag, through the printer. For any other spool there is nothing to read, so the amount is weighed and typed in once, and the guard counts it down from the prints it sees. Move that spool to another tray or another printer, re-weigh it, or let the guard miss a print, and the figure drifts.

The obvious fix would be to write the amount back onto the spool's tag. On a Bambu spool that cannot be done. Its data is covered by an RSA-2048 signature made with a key only Bambu Lab holds, and the AMS checks that signature every time it reads a tag, so a tag with one byte changed is rejected. A Bambu tag can be read. It can never be updated.

So the guard supports a second tag instead: a cheap NFC sticker you put on the spool yourself, in the open [OpenTag3D](https://opentag3d.info/) format. The AMS ignores it completely. The guard reads it, and writes it when you ask it to.

- [What you need](#what-you-need)
- [What goes on the tag](#what-goes-on-the-tag)
- [On the card](#on-the-card)
- [With a phone instead of a reader](#with-a-phone-instead-of-a-reader)
- [From the command line](#from-the-command-line)
- [What the guard does with it](#what-the-guard-does-with-it)
- [When a write is cut short](#when-a-write-is-cut-short)
- [What it will not do](#what-it-will-not-do)
- [If the standard changes](#if-the-standard-changes)

## What you need

An **NTAG215** sticker. It is the commonest NFC tag there is, it is what the OpenTag3D standard is sized for, and it costs a few pence. An NTAG216 works too and leaves far more room to spare. Every other tag is refused.

And one of these:

- **A USB reader** that Windows knows as a smart card reader (PC/SC). The ACR122U is the common one. Another must be able to pass a command to the tag as it is, so that the guard can ask the tag which type it is ("transparent exchange" in part 3 of the PC/SC specification). A bare PN532 module on a serial adapter is no such reader.
- **A phone** with an app that saves a tag's whole memory as a file and writes such a file to a tag: see [below](#with-a-phone-instead-of-a-reader).

Stick one tag on the spool, roughly 60 mm out from the centre. The standard suggests two, one on each side, so that a reader finds one whichever way round the spool goes on. To the guard two tags are two spools, and the one you do not write falls behind: use one.

## What goes on the tag

Two things, side by side.

The first is the **OpenTag3D record**: material, colour, diameter, weight, print and bed temperature, density, manufacturer, and the rest of the standard's fields. Other programs that read version 1 of the standard read it. It is not the guard's format, and nothing about it is specific to this program.

The second is the **guard's own record**, which the standard makes room for. It holds what the guard has to say about this particular spool:

| | |
|---|---|
| **How much is left** | and when that was so: when it was weighed or entered, or the last print in it was counted |
| **What the spool has given** | in how many prints, and what it was said to hold when the tag was first written: once it is empty, that is this spool's own accuracy |
| **Drying** | how many times, and when it was last dried |
| **Cost** | what it cost and in what currency, so the card can say what a plate takes of it |
| **Age** | when it was bought and first opened, which matters for PA and TPU |

Everything is optional. A spool you have only just weighed has an amount left and nothing else.

The accuracy figure is the point of the whole thing. On 2026-11-19 a 1 kg spool reported 105 g and ran dry after 84 to 85 g: an accuracy of about 0.80. The guard already learns how accurate each *tray* is. This is how accurate a *spool* is, and unlike the tray figure it travels with the spool, between trays and between printers.

When the guard makes a new tag it takes the material and colour from the tray, and the density and print temperature from the sliced plate where the plate prints that filament. Else it writes common figures for the material (PLA, PETG, ABS, ASA, TPU, PA, PC and PVA; 0 for any other). The bed temperature is always such a common figure, the diameter 1.75 mm. The full weight is what the printer reports, or 1000 g for a spool it cannot measure, and the manufacturer is "Unknown" for a spool without a Bambu tag. "Correct…" changes the full weight; the others can be changed with any app that writes the standard.

## On the card

The card's **Tag** tab holds one line until a tag was read. With a reader, "Read tag" waits half a minute for a tag to be laid on it. Then the tab shows what the tag says, and a row for each tray its spool may be in: what the guard counts there, what the tag says, what this plate needs of it, and where the tray's amount comes from: the tag, your own entry or the printer. The bar beside them has the colour of what the guard counts, not of what the tag says, and is grey where the guard knows no amount.

| Button | Does |
|---|---|
| Read tag | Reads the tag on the reader. Writes nothing. |
| Open tag file… | Reads a tag from the file a phone app saved. |
| Read into A3 | Enters the tag's amount for that tray, less the prints counted since the tag was written. Not offered for a tray the printer measures. |
| Write A3's amount | Writes what the guard counts in that tray at the moment the tag is written. For a tray the printer measures, the printer is asked for its reading, and what a running print still needs of it is taken off. A tag with nothing on it becomes that spool's. |
| Write prints to tag | Offered when prints were counted that are not on the tag: takes them off its amount and adds them to what the spool has given. The amount is then the one after the last of them, and dated so. |
| Note a drying | One more drying, today. |
| Correct… | A window with the tag's figures: what is left, the full weight, the price, the days it was bought, opened and last dried. Save writes the ones you changed. An amount you type counts as weighed: it is not taken while a print the guard has counted for this spool runs. |
| Finish the write | Offered when a write was cut short or never reached the tag: see [below](#when-a-write-is-cut-short). |

For a Bambu spool with a sticker of its own, the guard counts the printer's reading, never the tag's. Where the two are 10 g or more apart the tab says so, and by how much.

## With a phone instead of a reader

The file is the tag's whole memory, page by page from its first: as plain bytes (`.bin`: 540 for an NTAG215, 924 for an NTAG216, or up to 20 fewer where the app leaves out the pages at the end), or as the text file of the Flipper Zero (`.nfc`). A file with the NFC message alone is not enough, as it does not say which tag it is.

According to its own release notes, **NFC Tools on the iPhone** does both ways: it exports a tag's memory as `.bin` or `.nfc` (from version 2.37) and writes a `.bin` to a tag ("Write Dump", from 2.38). The Flipper Zero reads and writes `.nfc`. No app for Android is known to us that writes such a file; a phone of either kind can read the tag, as it is an ordinary NFC message without keys or encryption.

1. Save the tag's memory with the app, and bring the file to this computer. A new sticker has one too.
2. "Open tag file…" on the Tag tab. From there it goes as with a reader.
3. A change asks where to save the new file, in the form the old one had. Write that to the same tag with the app.

The new file differs from the old one only in the part for messages: the tag's number, its lock bytes and its settings are in it as they were. The guard takes the change as made when it next reads the tag, or a new file of it, with the change on it. Until then it counts the tag as it was, and as the tag of the tray it was in. Save more than one copy, and the guard knows them apart when it reads the tag: whichever the phone wrote, the prints that are not in it come off its amount, and no others. It keeps that for the last ten changes made to a tag. Of the fifty before those it keeps a name alone. An older copy is recognised, but which prints are missing from it is no longer known: the guard says so, and does not enter its amount until the spool is weighed. After more changes than that it does the same with any message it does not know, as that may be such a copy.

## From the command line

```powershell
python filament_guard.py tag read                      # what the tag on the reader says
python filament_guard.py tag read --into A3            # and its amount entered for tray A3
python filament_guard.py tag write --from A3           # tray A3's amount onto the tag
python filament_guard.py tag write --grams 742         # a weighed amount: the filament alone
python filament_guard.py tag write --prints            # the prints counted since the tag was written
python filament_guard.py tag write --dried 2026-12-24  # a drying, on that day or, without one, today
python filament_guard.py tag write --again             # a write that was cut short, finished
python filament_guard.py tag file SPOOL.bin --into A3  # as "read", from a phone app's file
python filament_guard.py tag file SPOOL.bin --prints --save NEW.bin   # as "write", into a new file
```

One thing is written at a time; `--from A3 --grams 742` goes together, for a new tag whose spool you have just weighed: the amount goes on the tag and is entered for tray A3, and the prints that follow are counted from it. (Where the printer measures the tray, its reading stays the amount there.) When the tag refuses the write, the tray has the amount it had, unless a print was counted off the new one meanwhile; when the write is cut short, the weighed amount stays (see [below](#when-a-write-is-cut-short)). With `--grams` alone no tray's amount changes until the tag is read into it. A weighed amount is not written while a print is known to draw on the spool, as it is not what will be left. A tag that holds another message, a link for example, is refused by `--from` unless you add `--replace`: that message is then gone. `--into` does not go with `--save`: the new copy is on no tag yet. `--wait N` is how many seconds to wait for the tag (30), `--printer` names the printer where two have that tray, and `--json` prints the tag as JSON. A tray is looked up on the printer, as `trays` does. The exit code is 0 when all that was asked is done, else 3 with one line of why. `--save` writes over no file.

## What the guard does with it

A reading off a tag is treated exactly like an amount you typed: one entry for the spool, counted down by the prints since. The check, the reserve and the subtraction for a print already running all behave as they always did. The card says that the amount came from a tag rather than from you, so you can see which it was.

Before it enters anything, the guard checks that the tag is for the filament in the tray. A tag that says PETG against a tray of PLA is refused, and says so, rather than quietly handing the check a figure for the wrong spool. A tag of another colour is not refused, and the tab says that the colours differ.

From then on the guard knows the spool by its tag. What each print it counts takes off the spool is kept for the tag, on this computer. Read the tag again before that is written to it, in the same tray, another tray or another printer, and those prints come off its amount first. The tab offers to write them; nothing is written until you press the button. A print is counted in full when it starts, as for every entered amount, so a tag written during a print holds what will be left after it: for a tray the printer measures, its reading less what the print still needs. Read back during the same print, the tag has that print off it already, and it is not taken off again. The guard follows a printer until such a print is over (at most two hours after it last heard of it printing), also when no amount is entered for it any more, so that the same job started again is not taken for it; where it cannot tell, the print comes off once more. When a print the guard cannot count draws on a tray the printer measures, its amount is not written.

A tag whose amount is from before a print, read in while that runs, says what the spool held before it, also when earlier prints were written to it meanwhile. The check takes the whole print off it at once, and the entered amount follows at the guard's next look at the printer.

A tag you erase and give to another spool is that spool's from then on: the prints kept for the old one are not taken off it, and the old one's tray is no longer tied to the tag. The same goes for a tag you write from another tray: once the guard has seen the write on the tag, it is that tray's. A write that never reached the tag changes nothing of that.

If a print the guard could not count drew on the spool, or may have, the tag's amount is too high by an amount nobody knows. That is also so when the guard did not follow the printer for ten minutes or more and then finds another job on it, as after the computer slept: what makes an entered amount out of date puts its spool's tag in doubt too. The guard then says so and does not enter it: weigh the spool, enter the amount, and write it to the tag. Until then an amount that was entered for a tagged spool stays as the most that spool can hold, where only a print made it doubtful: a plate that needs more is "not enough", in words like "A4 holds at most 500 g", and one that needs less is "unknown". After a stretch in which the guard did not follow the printer, another spool may be in the tray, and there is no such limit.

## When a write is cut short

A tag can be taken off the reader in the middle of a write. The guard writes only the pages that change, and it first sets the length of the tag's message to nothing and sets the right length last. A tag left in between therefore reads as empty, to the guard and to every phone, and never as a wrong amount. After the last page the whole tag is read back and compared.

The guard says when a write was cut short, and recognises such a tag when it is read again. It has kept what it was writing: lay the tag back and press "Finish the write" (`tag write --again`). The prints it counts in between are kept for the tag. A copy saved for a phone meanwhile takes the place of that write, as it is the later change. A tag that was taken away before its first page was written is as it was, and so is the tray it belongs to: read again, the guard says that nothing was written, and "Finish the write" then makes that write. An amount you weighed for a tray in the same command (`tag write --from A3 --grams 742`) stays entered for that tray when the write is cut short, also when the tag took nothing of it: it is what you weighed. Only when the tag refuses the write, and the guard has read it again and found it unchanged, does the tray get the amount back that it had. Where the reader does not say whether the tag took a page, the guard reads the tag to see. On another computer, which has not, write a tray's amount to it instead; its history is then lost.

## What it will not do

- **It will not write to your printer.** The guard sends the printer no command that changes it, with or without tags.
- **It will not write to a Bambu tag.** It could not (see the signature, above), and it does not try: it sends such a tag no key and no write.
- **It will not lock a tag**, or set a password, or write any page outside the part for messages. A sticker the guard has written can be erased and used for something else. One that is not set up for NFC messages has to be formatted with a phone app first.
- **It will not write by itself.** Every write is one press of a button or one command.
- **It will not make the AMS read these tags.** The AMS does not read this kind of tag at all. These tags are for the guard, for your phone, and for any other program that speaks the standard.
- **It will not go online.** The OpenTag3D memory map the guard reads ships with the guard and is read from disk, never fetched.

## If the standard changes

The guard does not have the tag's field layout written into its code. It reads the layout from `opentag3d_spec.json`, which ships beside the program, and which is version 1.003 of the standard.

A tag written to a newer revision than the guard knows still reads, with a warning, and a write leaves every byte of its standard record as it was, but for a full weight you correct. A tag from a newer *major* revision is refused rather than misread, and not written over. That is so for version 2, which the standard has reached since. And if a newer version of the guard writes a field this one does not know, this one keeps it instead of throwing it away.
