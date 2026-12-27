# Spool tags the guard can write

> **Not in use yet.** The code that reads and builds these tags is in the guard, and tested. No command, card button or reader calls it so far: today nothing on this page happens by itself. It describes what the tags are for.

The guard reads how much is left on a Bambu spool from the spool's own RFID tag, through the printer. For any other spool there is nothing to read, so the amount is weighed and typed in once, and the guard counts it down from the prints it sees. Move that spool to another tray or another printer, re-weigh it, or let the guard miss a print, and the figure drifts.

The obvious fix would be to write the amount back onto the spool's tag. On a Bambu spool that cannot be done. Its data is covered by an RSA-2048 signature made with a key only Bambu Lab holds, and the AMS checks that signature every time it reads a tag, so a tag with one byte changed is rejected. A Bambu tag can be read. It can never be updated.

So the guard supports a second tag instead: a cheap NFC sticker you put on the spool yourself, in the open [OpenTag3D](https://opentag3d.info/) format. The AMS ignores it completely. The guard reads it, and writes it.

## What you need

An **NTAG215** sticker. It is the commonest NFC tag there is, it is what the OpenTag3D standard is sized for, and it costs a few pence. An NTAG216 works too and leaves far more room to spare; the guard uses whichever you give it.

To read and write them you need any ordinary NFC reader — a PN532 module on USB is the cheap choice. A phone can read and write the same tags, because the format is an ordinary NDEF record with no keys and no encryption.

Stick one on each end of the spool, across from each other, roughly 60 mm out from the centre, so it reads whichever way round the spool goes on.

## What goes on the tag

Two things, side by side.

The first is the **OpenTag3D record**: material, colour, diameter, weight, print and bed temperature, density, manufacturer, and the rest of the standard's fields. Any other program that speaks OpenTag3D reads it — another slicer, another spool tracker, a phone app. It is not the guard's format, and nothing about it is specific to this program.

The second is the **guard's own record**, which the standard makes room for. It holds what the guard has to say about this particular spool:

| | |
|---|---|
| **How much is left** | and when that was last worked out |
| **What the spool has delivered** | against what it claimed, which is this spool's own accuracy |
| **Drying** | how many times, and when it was last dried |
| **Cost** | what it cost and in what currency, so the guard can price a print |
| **Age** | when it was first opened, which matters for PA and TPU |

Everything is optional. A spool you have only just weighed has an amount left and nothing else.

The accuracy figure is the point of the whole thing. On 2026-11-19 a 1 kg spool reported 105 g and ran dry after 84 to 85 g: an accuracy of about 0.80. The guard already learns how accurate each *tray* is. This is how accurate a *spool* is, and unlike the tray figure it travels with the spool, between trays and between printers.

## What the guard does with it

A reading off a tag is treated exactly like an amount you typed: one entry for the spool, counted down by the prints since. The check, the reserve and the subtraction for a print already running all behave as they always did. The card says that the amount came from a tag rather than from you, so you can see which it was.

Before it enters anything, the guard checks that the tag is for the filament in the tray. A tag that says PETG against a tray of PLA is refused, and says so, rather than quietly handing the check a figure for the wrong spool.

After a print, the guard takes what the print used off the amount on the tag and adds to what the spool has delivered.

## What it will not do

- **It will not write to your printer.** The guard sends the printer no command that changes it, with or without tags.
- **It will not write to a Bambu tag.** It cannot: see the signature, above.
- **It will not make the AMS read these tags.** The AMS does not read this kind of tag at all. These tags are for the guard, for your phone, and for any other program that speaks the standard.
- **It will not go online.** The OpenTag3D memory map the guard reads ships with the guard and is read from disk, never fetched.

## If the standard changes

The guard does not have the tag's field layout written into its code. It reads the layout from `opentag3d_spec.json`, which ships beside the program. A later revision of OpenTag3D is a matter of replacing that file.

A tag written to a newer revision than the guard knows still reads, with a warning. A tag from a newer *major* revision is refused rather than misread. And if a newer version of the guard writes a field this one does not know, this one keeps it instead of throwing it away.
