"""A spool's NFC tag on a USB reader: the tag's number, its type and its memory read, the pages that change written and
read back. Through Windows' own smart card service (winscard.dll, PC/SC), with no driver or package of the guard's own.

It is a file of its own because it is the one that talks to this hardware: guard_tag knows what a tag's bytes mean and
touches no reader, and guard_tagcard shows them. Everything that reaches a reader goes through winscard(): the tests put a
stand-in of those calls, with an NTAG215's memory behind it, in its place (tests/fake_reader.py).

BUILT FROM THE PUBLISHED FORMATS AND NOT YET TRIED ON A READER OR A TAG: there was none to try it on.

What is sent to a reader (hexadecimal), and where each command is published:
  FF CA 00 00 00                  the tag's number (UID)
      PC/SC part 3, 3.2.2.1.3 "Get Data"; ACS, "ACR122U Application Programming Interface" 2.03, 4.1
  FF B0 00 pp 10                  four pages from page pp (an NTAG's READ, 30h)
      PC/SC part 3, "Read Binary"; ACR122U API, 5.3
  FF D6 00 pp 04 d0 d1 d2 d3      one page written (an NTAG's WRITE, A2h)
      PC/SC part 3, "Update Binary"; ACR122U API, 5.4
  the tag's type, GET_VERSION (60h: NXP, "NTAG213/215/216" data sheet 3.2, 10.1 and table 28), which PC/SC has no command
  for, so it goes to the tag as it is:
    an ACR122U: FF 00 00 00 03 D4 42 60
      ACR122U API, 6.1 "Direct Transmit", with InCommunicateThru (D4 42) of NXP's "PN532 User Manual" (UM0701-02), 7.3.9;
      answered D5 43 00 and the tag's eight bytes. Not InDataExchange (D4 40): there 60h is MIFARE Classic's key.
    any other reader: FF C2 00 00 02 81 00 00, FF C2 00 01 0A 5F 46 04 88 13 00 00 95 01 60 00, FF C2 00 00 02 82 00 00
      PC/SC part 3, supplemental document for contactless ICCs 2.02, 4.1, 4.2 and 5.6 (tags 81, 82 and 95; 97 the answer)
Nothing else is sent. No key is loaded and none is tried (FF 82, FF 86, FF 88), so no MIFARE Classic tag, Bambu's among
them, is ever authenticated or written. A tag is asked its type only once it has shown by its first pages that it is no
MIFARE Classic, to which 60h would be the start of an authentication. Pages below 4 (number, lock bytes, capability
container) and past the user memory (lock bytes, configuration, password) are read and never written.

A page an NTAG has written stays; a tag can be taken away between two of them. steps() therefore sets the message's length
to 0 first and to what it is last, as the NFC Forum's Type 2 Tag specification has it: a tag left in between reads as an
empty message with data behind it, never as a wrong amount (guard_tag.cut_short)."""
import sys, time, ctypes, threading, contextlib
from dataclasses import dataclass, field
import guard_tag

WAIT = 30.0                                # seconds a read or a write waits for the tag
SLICE = 0.5                                # seconds of one wait inside that
PAGE, READ = 4, 16                         # bytes of a page, and of what one READ gives: four pages
WRITING = threading.Event()                 # pages are going to a tag now (finish)
CONTACTLESS = bytes.fromhex('3B8F8001804F0CA000000306')   # how the ATR of a contactless storage card begins (PC/SC part 3, 3.1.3.2.3.1)
CLASSIC = (0x0001, 0x0002, 0x0026, 0x0036, 0x0037, 0x0038, 0x0039)   # its card names of MIFARE Classic 1K, 4K, Mini, and Plus in Classic's modes
NOT_READERS = ('windows hello', 'microsoft virtual smart card')      # smart cards Windows makes up itself: listed as readers, and no tag can lie on one

# winscard.h
SCOPE_USER, SHARE_SHARED, PROTOCOL_T0, PROTOCOL_T1, LEAVE_CARD = 0, 2, 1, 2, 0
STATE_CHANGED, STATE_PRESENT, STATE_MUTE = 0x2, 0x20, 0x200
NO_READER = (0x8010001D, 0x8010001E, 0x8010002E, 0x80100009, 0x80100017)      # no service, service stopped, no readers, unknown reader, reader gone
TIMEOUT, GONE = 0x8010000A, (0x80100069, 0x80100068, 0x8010000C, 0x80100066, 0x8010002F, 0x80100016, 0x1F, 0x8010000F)   # removed, reset, none there, not answering, a failed exchange
HELD = 0x8010000B                          # another program has the tag to itself


class ReaderError(guard_tag.OpenTagError):
    """Why a tag could not be read or written, in words for the card and the command."""

class NoReader(ReaderError): pass
class TagGone(ReaderError): pass
class Refused(ReaderError): pass

class CutShort(ReaderError):
    """The tag went while it was being written: some of its pages are new and its message is not whole."""


class READERSTATE(ctypes.Structure):
    _fields_ = [('reader', ctypes.c_wchar_p), ('user', ctypes.c_void_p), ('current', ctypes.c_uint32), ('event', ctypes.c_uint32),
                ('atr_len', ctypes.c_uint32), ('atr', ctypes.c_ubyte * 36)]

class IO_REQUEST(ctypes.Structure):
    _fields_ = [('protocol', ctypes.c_uint32), ('length', ctypes.c_uint32)]

_DLL = []
def winscard():
    """winscard.dll with the types of the calls used here. NoReader off Windows."""
    if not _DLL:
        if sys.platform != 'win32': raise NoReader('tag readers are reached through Windows')
        d, n, p = ctypes.WinDLL('winscard'), ctypes.c_uint32, ctypes.POINTER
        handle = ctypes.c_size_t                                            # SCARDCONTEXT and SCARDHANDLE are pointer-sized
        for name, types in {'SCardEstablishContext': (n, ctypes.c_void_p, ctypes.c_void_p, p(handle)), 'SCardReleaseContext': (handle,),
                            'SCardListReadersW': (handle, ctypes.c_wchar_p, ctypes.c_void_p, p(n)),
                            'SCardGetStatusChangeW': (handle, n, p(READERSTATE), n),
                            'SCardConnectW': (handle, ctypes.c_wchar_p, n, n, p(handle), p(n)), 'SCardDisconnect': (handle, n),
                            'SCardBeginTransaction': (handle,), 'SCardEndTransaction': (handle, n),
                            'SCardTransmit': (handle, p(IO_REQUEST), ctypes.c_char_p, n, ctypes.c_void_p, ctypes.c_void_p, p(n))}.items():
            fn = getattr(d, name); fn.argtypes, fn.restype = types, n
        _DLL.append(d)
    return _DLL[0]

def ask(code, doing):
    """Raises for a return code of winscard that is not 0, in words."""
    code &= 0xFFFFFFFF
    if not code: return
    if code in NO_READER: raise NoReader('no tag reader is connected')
    if code in GONE: raise TagGone('the tag was taken away, or lies where the reader cannot reach it')
    if code == HELD: raise ReaderError('another program is using the tag reader: close it and try again')
    raise ReaderError(f'{doing} failed (Windows smart card error {code:08X})')


# ---------------------------------------------------------------- readers and the tag that is laid on one

@contextlib.contextmanager
def context():
    dll, ctx = winscard(), ctypes.c_size_t()
    ask(dll.SCardEstablishContext(SCOPE_USER, None, None, ctypes.byref(ctx)), 'reaching the smart card service')
    try: yield ctx
    finally: dll.SCardReleaseContext(ctx)

def names(ctx):
    dll, size = winscard(), ctypes.c_uint32(0)
    ask(dll.SCardListReadersW(ctx, None, None, ctypes.byref(size)), 'listing the tag readers')
    buf = ctypes.create_unicode_buffer(size.value + 1)
    ask(dll.SCardListReadersW(ctx, None, buf, ctypes.byref(size)), 'listing the tag readers')
    return [n for n in buf[:size.value].split('\0') if n and not n.lower().startswith(NOT_READERS)]

def readers():
    """The readers connected now, by name; [] when there is none. It waits for nothing, and asks no reader anything."""
    try:
        with context() as ctx: return names(ctx)
    except (ReaderError, OSError): return []

def card_name(atr):
    """The PC/SC name of the contactless storage card an ATR stands for (3 = MIFARE Ultralight, the family NTAG is of), or
    None for a card that is none: a bank card, a phone, a key in a contact reader."""
    return int.from_bytes(atr[13:15], 'big') if atr[:12] == CONTACTLESS and len(atr) >= 15 else None

def classic(atr):
    """A MIFARE Classic by its ATR, a Bambu tag among them: by its card name, or by the SAK where the reader gives that (FF xx)."""
    name = card_name(atr)
    return name in CLASSIC or (name is not None and name >> 8 == 0xFF and bool(name & 0x18))

def lay(ctx, seconds):
    """(the reader, the ATR) of the tag that lies on a reader, or is laid on one within `seconds`. What is no contactless
    storage card is passed over (a security key stays in its reader), and named when nothing else comes."""
    dll, found, odd, end = winscard(), names(ctx), None, time.monotonic() + seconds
    if not found: raise NoReader('no tag reader is connected')
    states = (READERSTATE * len(found))()
    for state, name in zip(states, found): state.reader = name
    first = True
    while True:
        left = max(0.0, end - time.monotonic())
        code = dll.SCardGetStatusChangeW(ctx, 0 if first else int(min(left, SLICE) * 1000), states, len(found)) & 0xFFFFFFFF
        if code != TIMEOUT: ask(code, 'waiting for a tag')
        for state in states:
            if state.event & STATE_PRESENT and not state.event & STATE_MUTE and (first or state.event & STATE_CHANGED):
                atr = bytes(state.atr[:state.atr_len])
                if card_name(atr) is not None: return state.reader, atr
                odd = state.reader
            state.current = state.event & ~STATE_CHANGED
        first = False
        if not left: raise TagGone(f'what lies on {odd} is no NFC tag the guard can use' if odd else f'no tag was laid on the reader within {seconds:.0f} seconds')


# ---------------------------------------------------------------- one tag

@dataclass
class Dump:
    """A tag as it was read. memory: from page 0 to the end of the tag as far as it could be read; area: the part of the
    user memory the tag's capability container gives to messages."""
    uid: str
    kind: str
    memory: bytes
    reader: str = field(default='', compare=False)

    @property
    def room(self):
        """Bytes for messages: what the capability container says (496 on an NTAG215, 872 on an NTAG216), which is as far
        as a phone reads, and never more than the type has."""
        return min(self.memory[PAGE * 3 + 2] * 8, guard_tag.capacity_of(self.kind))

    @property
    def area(self):
        start = guard_tag.FIRST_PAGE * PAGE
        return self.memory[start:start + self.room]

    def holding(self, area):
        """The tag's memory with area in place of its own: nothing outside the user memory is touched."""
        start = guard_tag.FIRST_PAGE * PAGE
        if len(area) != self.room: raise ReaderError(f'{len(area)} bytes for a tag that holds {self.room}')
        return self.memory[:start] + area + self.memory[start + len(area):]

def last_page(kind):
    """The last page of a type's user memory; the page after it holds the dynamic lock bytes, the next the configuration."""
    return guard_tag.FIRST_PAGE + guard_tag.capacity_of(kind) // PAGE - 1

def number_of(memory):
    """The tag's number from its first pages, with its check bytes right (ISO/IEC 14443-3: BCC0 = 88h xor UID0..2, BCC1 =
    UID3..6 xored), or None: then these are not the first pages of such a tag."""
    a, b = memory[:4], memory[4:9]
    if len(memory) < 9 or a[0] != 0x04 or 0x88 ^ a[0] ^ a[1] ^ a[2] != a[3] or b[0] ^ b[1] ^ b[2] ^ b[3] != b[4]: return None   # 04: NXP
    return (a[:3] + b[:4]).hex().upper()

def sound(dump):
    """Raises where a tag is not one to write to: not set up for messages, set to read only, locked or behind a password.
    Nothing of that is changed by the guard: every one of those pages can be written only once, or locks the tag's owner out."""
    cc = dump.memory[12:16]
    if cc[0] != 0xE1 or cc[1] >> 4 != 1: raise ReaderError('the tag is not set up for NFC messages: format it with a phone app first')
    if cc[3] & 0x0F: raise ReaderError('the tag is set to read only: it can be read, not written')
    end = PAGE * (last_page(dump.kind) + 1)
    locks, config = dump.memory[end:end + 2], dump.memory[end + PAGE:end + 2 * PAGE]
    if dump.memory[10] & 0xF0 or dump.memory[11] or any(locks): raise ReaderError('the tag is locked: it can be read, not written')
    if len(config) == PAGE and config[3] <= last_page(dump.kind): raise ReaderError('the tag is protected by a password: remove it with the app that set it')

def steps(old, new):
    """[(page, its four bytes)] to write for a tag that holds old to hold new, both whole memories: the pages that differ,
    and no others. More than one page cannot change at once, so the message is first given the length 0 and gets its own
    length with the last page: until then the tag reads as one with nothing on it."""
    if len(old) != len(new): raise ReaderError('the tag and what is to be written are not of one size')
    at = lambda memory, page: memory[PAGE * page:PAGE * page + PAGE]
    pages = [p for p in range(len(old) // PAGE) if at(old, p) != at(new, p)]
    if not pages: return []
    start = guard_tag.FIRST_PAGE * PAGE
    found = guard_tag.find_ndef(new[start:])
    if len(pages) == 1 or not found: return [(p, at(new, p)) for p in pages]
    length = start + found[0] + 1                                           # the length's first byte: 0 there is an empty message
    switch = length // PAGE
    def emptied(memory):
        page = bytearray(at(memory, switch)); page[length % PAGE] = 0
        rest = PAGE - 1 - length % PAGE
        if rest: page[-rest:] = bytes((0xFE,)).ljust(rest, b'\0')           # and the end mark behind it, where the page has room: as an empty tag leaves the factory
        return bytes(page)
    empty = emptied(new)
    return ([(switch, empty)] if at(old, switch) != empty else []) + [(p, at(new, p)) for p in pages if p != switch] + [(switch, at(new, switch))]


class Tag:
    """A tag on a reader, held by the guard alone while it is used."""
    def __init__(self, ctx, reader):
        self.dll, self.reader, self.card, used = winscard(), reader, ctypes.c_size_t(), ctypes.c_uint32()
        ask(self.dll.SCardConnectW(ctx, reader, SHARE_SHARED, PROTOCOL_T0 | PROTOCOL_T1, ctypes.byref(self.card), ctypes.byref(used)), 'reaching the tag')
        self.request = IO_REQUEST(used.value, ctypes.sizeof(IO_REQUEST))
        try: ask(self.dll.SCardBeginTransaction(self.card), 'reaching the tag')
        except ReaderError: self.dll.SCardDisconnect(self.card, LEAVE_CARD); raise

    def close(self):
        self.dll.SCardEndTransaction(self.card, LEAVE_CARD); self.dll.SCardDisconnect(self.card, LEAVE_CARD)

    def send(self, apdu):
        """(what the reader answers, whether it says that it was done)."""
        buf, size = ctypes.create_string_buffer(264), ctypes.c_uint32(264)
        ask(self.dll.SCardTransmit(self.card, ctypes.byref(self.request), bytes(apdu), len(apdu), None, buf, ctypes.byref(size)), 'the exchange with the tag')
        out = buf.raw[:size.value]
        return out[:-2], out[-2:] == b'\x90\x00'

    def pages(self, page):
        """Four pages from this one on, or None where the tag does not give them."""
        data, done = self.send(bytes((0xFF, 0xB0, 0x00, page, READ)))
        return data if done and len(data) == READ else None

    def version(self):
        """The tag's answer to GET_VERSION, or None where it, or this reader, gives none."""
        if 'ACR122' in self.reader.upper():
            data, done = self.send(bytes.fromhex('FF00000003D44260'))
            return data[3:] if done and data[:3] == b'\xD5\x43\x00' and len(data) == 11 else None
        if not self.send(bytes.fromhex('FFC2000002810000'))[1]: return None
        try: data, done = self.send(bytes.fromhex('FFC200010A5F46048813000095016000'))   # 5F46: 5000 microseconds for the answer (table 27)
        finally: self.send(bytes.fromhex('FFC2000002820000'))
        i = data.find(b'\x97\x08') if done else -1
        return data[i + 2:i + 10] if i >= 0 and len(data) >= i + 10 else None

    def read(self):
        """The tag whole, as a Dump, once it has shown that it is of a type the guard knows."""
        data, done = self.send(bytes.fromhex('FFCA000000'))
        head = self.pages(0)
        uid = number_of(head) if head else None
        if not done or uid is None or data.hex().upper() != uid: raise ReaderError(not_one())      # a MIFARE Classic gives no page without its key, and ends here
        version = self.version()
        if version is None: raise ReaderError('the tag did not say what type it is, or this reader has no way to ask it: the guard uses no tag it cannot tell')
        kind = next((name for name, v in guard_tag.TAG_VERSIONS.items() if v == version and name in guard_tag.TAG_TYPES), None)
        if kind is None: raise ReaderError(not_one())
        memory, last = bytearray(head), last_page(kind)
        for page in range(4, last + 1, 4):
            more = self.pages(page)
            if more is None: raise ReaderError(f'page {page} of the tag cannot be read: it is protected, or lies badly on the reader')
            memory += more[:PAGE * (last + 1 - page)]
        memory += self.pages(last + 1) or b''                               # lock bytes, configuration, and a password that reads as 0
        return Dump(uid, kind, bytes(memory), self.reader)

    def write(self, page, data):
        """One page of the user memory. True when the tag took it."""
        if not guard_tag.FIRST_PAGE <= page or len(data) != PAGE: raise ReaderError(f'page {page} is not one the guard writes')
        return self.send(bytes((0xFF, 0xD6, 0x00, page, PAGE)) + data)[1]

def not_one():
    return f"this is not a tag the guard uses ({', '.join(guard_tag.TAG_TYPES)}). A Bambu spool's own tag can only be read by the printer"

@contextlib.contextmanager
def tag(seconds):
    with context() as ctx:
        reader, atr = lay(ctx, seconds)
        if classic(atr): raise ReaderError(not_one())                         # before anything is sent to it
        held = Tag(ctx, reader)
        try: yield held
        finally: held.close()

def read(seconds=WAIT):
    """The tag that is laid on a reader within `seconds`, as a Dump. ReaderError says why not."""
    with tag(seconds) as t: return t.read()

def write(dump, area, seconds=WAIT):
    """Writes area to the tag that dump was read from, and gives the tag as it was read back. area: the bytes, or what gives
    them, called once the tag lies there, is the same and can be written, and ahead of its first page: what is written is
    then as it is at that moment, not as it was when the wait began. Refused when the tag did not take the first page and,
    read again, holds what it held; a ReaderError, with nothing written, when another tag lies there or this one has changed
    since. CutShort when the tag went in the middle, or may have."""
    with tag(seconds) as t:
        now = t.read()
        if now.uid != dump.uid: raise ReaderError('another tag lies on the reader: read it first, or lay the first one back')
        if now.memory != dump.memory: raise ReaderError('the tag has changed since it was read: read it again')
        sound(now)
        new = now.holding(area() if callable(area) else area); todo, done = steps(now.memory, new), 0
        WRITING.set()
        try:
            for page, data in todo:
                if not t.write(page, data):
                    holds = t.read().memory                                 # the reader says the same (63 00) of a page the tag took and whose answer was lost
                    if holds == new: break
                    if not done and holds == now.memory: raise Refused(f'the tag did not take page {page}. Nothing was written')
                    raise ReaderError(f'the tag did not take page {page}, or its answer was lost')
                done += 1
            back = t.read()
        except Refused: raise
        except ReaderError as e:                                            # also at the first page: whether the tag took it before it went is not known
            raise CutShort(f'the write was cut short after {done} of {len(todo)} pages ({e}): ' + ('the tag is not whole' if done else 'whether the tag took the first is not known') + '. Lay it back and finish the write') from None
        finally: WRITING.clear()
        if back.memory != new: raise CutShort('the tag does not hold what was written: lay it back and finish the write')
        return back


def finish(wait=5.0):
    """The guard ends: a write whose pages are going to the tag is given the second it takes. One that still waits for its tag is not."""
    end = time.monotonic() + wait
    while WRITING.is_set() and time.monotonic() < end: time.sleep(0.02)


# ---------------------------------------------------------------- the phone way: the tag's memory as a file

FORMS, FLIPPER = ('.bin', '.nfc'), b'Filetype:'      # the endings of the files, and how the text of a .nfc one begins

def of_file(data, name=''):
    """A tag from a file a phone app saved of it: its memory page by page from page 0, as plain bytes (.bin) or as the text
    of a Flipper file (.nfc: "Page 4: 03 FF 01 10"). Its type is told by the file's own word for it, or by its size and its
    capability container."""
    version = None
    if data.startswith(FLIPPER):
        text = {k.strip(): v.strip() for k, _, v in (line.partition(':') for line in data.decode('utf-8', 'replace').splitlines())}
        try:
            count = next((n for n in range(256) if f'Page {n}' not in text), 256)
            memory = bytes.fromhex(''.join(text[f'Page {n}'] for n in range(count)))
            version = bytes.fromhex(text.get('Mifare version', '')) or None
        except ValueError: raise ReaderError('the file cannot be read: a page in it is no list of bytes') from None
        if len(memory) != count * PAGE: raise ReaderError('the file cannot be read: a page in it is not four bytes')
    else: memory = bytes(data)
    kind = next((k for k, size in guard_tag.TAG_TYPES.items() if (version in (guard_tag.TAG_VERSIONS.get(k), None))
                 and 0 <= len(memory) - (guard_tag.FIRST_PAGE * PAGE + size) <= 5 * PAGE), None)      # with the lock, configuration and password pages, or without some
    if kind is None or memory[12] != 0xE1: raise ReaderError(f"the file is not the whole memory of a tag the guard uses ({', '.join(guard_tag.TAG_TYPES)})")
    return Dump(number_of(memory) or '', kind, memory, name)

def to_file(dump, area, data):
    """The file for dump with area in it, in the form it came in (data: what the file held): a Flipper file keeps every
    line but those of the pages that change."""
    sound(dump)
    new = dump.holding(area)
    if not data.startswith(FLIPPER): return new
    lines = data.decode('utf-8', 'replace').splitlines(keepends=True)
    for i, line in enumerate(lines):
        key, _, _ = line.partition(':')
        if key.startswith('Page ') and key[5:].isdigit():
            n = int(key[5:]); lines[i] = f"{key}: {new[PAGE * n:PAGE * n + PAGE].hex(' ').upper()}{line[len(line.rstrip()):]}"
    return ''.join(lines).encode('utf-8')
