"""A stand-in for the hardware behind guard_reader: winscard.dll's calls as Windows makes them (return codes, buffers and
structures filled in through the pointers they are given), a USB reader that answers the PC/SC commands, and on it a tag
with an NTAG21x's memory, as NXP's data sheet has it: four pages a READ, one a WRITE, NAK where it takes neither, lock bytes
and capability container that only gain bits. Written from the same published documents as guard_reader: it proves the code
against those, not against a reader."""
import guard_reader

PRESENT, EMPTY, CHANGED = 0x20, 0x10, 0x2
REMOVED, NO_CARD, TIMEOUT, NO_SERVICE, NO_READERS, HELD = 0x80100069, 0x8010000C, 0x8010000A, 0x8010001D, 0x8010002E, 0x8010000B

def storage_atr(name):
    """The ATR a PC/SC reader makes up for a contactless storage card of this name."""
    return bytes.fromhex('3B8F8001804F0CA000000306') + b'\x03' + name.to_bytes(2, 'big') + bytes(4) + b'\x68'


class Ntag:
    """An NTAG215 (or 216, 213) as it leaves the factory. sent: every command the reader gave it, as bytes."""
    KINDS = {'NTAG213': (45, 0x12, 0x0F), 'NTAG215': (135, 0x3E, 0x11), 'NTAG216': (231, 0x6D, 0x13)}

    def __init__(self, kind='NTAG215', uid='04A7B862C21B90'):
        pages, size, storage = self.KINDS[kind]
        self.atr, self.pages, self.sent, self.nak, self.worn = storage_atr(3), pages, [], set(), set()     # nak: pages it does not take; worn: pages it takes and does not keep
        u = bytes.fromhex(uid)
        self.uid, self.version = u, bytes((0, 4, 4, 2, 1, 0, storage, 3))
        self.memory = bytearray(4 * pages)
        self.memory[:16] = bytes((*u[:3], 0x88 ^ u[0] ^ u[1] ^ u[2], *u[3:], u[3] ^ u[4] ^ u[5] ^ u[6], 0x48, 0, 0, 0xE1, 0x10, size, 0))
        self.memory[16:20] = bytes.fromhex('0300FE00')                    # data sheet, 8.5.6
        self.lock = pages - 5                                               # dynamic lock bytes, two pages of configuration, password, PACK
        self.memory[4 * self.lock:] = bytes.fromhex('000000BD' '040000FF' '00050000' 'FFFFFFFF' '00000000')

    def area(self): return bytes(self.memory[16:4 * self.lock])

    def raw(self, command):
        """The tag's answer to a command of its own, or None for a NAK."""
        self.sent.append(bytes(command)); op = command[0]
        if op == 0x60 and len(command) == 1: return self.version
        if op == 0x30:
            if command[1] >= self.pages: return None
            shown = self.memory[:4 * (self.pages - 2)] + bytes(8)          # the password reads as 0
            return bytes(b for i in range(4) for b in shown[4 * ((command[1] + i) % self.pages):][:4])
        if op == 0xA2:
            page, data = command[1], command[2:6]
            if page < 2 or page >= self.pages or page in self.nak or page >= self.memory[4 * (self.lock + 1) + 3]: return None
            locked = self.memory[10] >> page & 1 if page < 8 else self.memory[11] >> (page - 8) & 1 if page < 16 else page < self.lock and self.memory[4 * self.lock] >> ((page - 16) // 16) & 1
            if page >= 4 and locked: return None
            at = 4 * page
            if page in self.worn: return b'\x0A'
            if page == 2: self.memory[at + 2] |= data[2]; self.memory[at + 3] |= data[3]
            elif page in (3, self.lock): self.memory[at:at + 4] = bytes(a | b for a, b in zip(self.memory[at:at + 4], data))
            else: self.memory[at:at + 4] = data
            return b'\x0A'
        return None

    def written(self): return [c[1] for c in self.sent if c[0] == 0xA2]


class Classic:
    """A MIFARE Classic 1K, as a Bambu spool carries: it gives nothing before a key was tried, and any command sent to it is kept."""
    atr, uid = storage_atr(1), bytes.fromhex('7C2A9F31')
    def __init__(self): self.sent = []
    def raw(self, command): self.sent.append(bytes(command)); return None

class Key:
    """A security key in a reader of its own: a smart card, and no storage card."""
    atr, sent = bytes.fromhex('3BFD1300008131FE158073C021C057597562694B657940'), []


class Reader:
    """winscard.dll, with these readers and a tag on the first or none. takes: exchanges until the tag is taken away; apdus:
    every one sent."""
    def __init__(self, tag=None, names=('ACS ACR122U PICC Interface 0',), service=True):
        self.tag, self.names, self.service = tag, list(names), service
        self.keys, self.apdus, self.takes, self.held, self.open, self.session = {}, [], None, False, 0, False
        self.waits, self.arrives = 0, None                                  # looks for a tag so far; (at which look a tag is laid on, the tag)

    def on(self, name): return self.tag if self.names and name == self.names[0] else self.keys.get(name)

    def SCardEstablishContext(self, scope, a, b, ctx):
        if not self.service: return NO_SERVICE
        ctx._obj.value = 7; self.open += 1; return 0
    def SCardReleaseContext(self, ctx): self.open -= 1; return 0

    def SCardListReadersW(self, ctx, groups, buf, size):
        if not self.names: return NO_READERS
        text = ''.join(n + '\0' for n in self.names) + '\0'
        if buf is not None:
            for i, c in enumerate(text): buf[i] = c
        size._obj.value = len(text); return 0

    def SCardGetStatusChangeW(self, ctx, ms, states, n):
        self.waits += 1
        if self.arrives and self.waits >= self.arrives[0]: self.tag, self.arrives = self.arrives[1], None
        changed = False
        for s in states:
            tag = self.on(s.reader); now = PRESENT if tag else EMPTY
            if s.current & (PRESENT | EMPTY) != now: s.event = now | CHANGED; changed = True
            else: s.event = now
            atr = tag.atr if tag else b''
            s.atr_len = len(atr); s.atr[:len(atr)] = atr
        return 0 if changed else TIMEOUT

    def SCardConnectW(self, ctx, reader, share, protocols, card, used):
        if self.held: return HELD
        if not self.on(reader): return NO_CARD
        card._obj.value, used._obj.value = 42, 2; self.reader = reader; self.open += 1; return 0
    def SCardDisconnect(self, card, how): self.open -= 1; return 0
    def SCardBeginTransaction(self, card): return 0
    def SCardEndTransaction(self, card, how): return 0

    def SCardTransmit(self, card, request, apdu, n, back, buf, size):
        assert (request._obj.protocol, request._obj.length) == (2, 8) and len(apdu) == n and size._obj.value >= 258
        if self.takes is not None:
            if self.takes == 0: self.tag, self.takes = None, None
            else: self.takes -= 1
        if not self.tag: return REMOVED
        self.apdus.append(bytes(apdu)); out = self.answer(bytes(apdu))
        for i, b in enumerate(out): buf[i] = b
        size._obj.value = len(out); return 0

    def answer(self, a):
        """What the reader gives back for a PC/SC command: data and 90 00, or 63 00 where the tag did not answer."""
        ok, no = b'\x90\x00', b'\x63\x00'
        acr = 'ACR122' in self.reader
        if a == bytes.fromhex('FFCA000000'): return self.tag.uid + ok
        if a[:3] == b'\xFF\xB0\x00' and len(a) == 5: data = self.tag.raw(bytes((0x30, a[3]))); return data[:a[4]] + ok if data else no
        if a[:3] == b'\xFF\xD6\x00' and a[4] == 4 and len(a) == 9: return ok if self.tag.raw(bytes((0xA2, a[3])) + a[5:]) else no
        if acr and a[:4] == b'\xFF\x00\x00\x00' and a[4] == len(a) - 5 and a[5:7] == b'\xD4\x42':
            data = self.tag.raw(a[7:]); return (b'\xD5\x43\x00' + data if data else b'\xD5\x43\x01') + ok    # 01: the tag did not answer in time
        if not acr and a[:3] == b'\xFF\xC2\x00' and a[4] == len(a) - 6 and a[-1] == 0:
            fine, body = bytes.fromhex('C003009000'), a[5:-1]
            if a[3] == 0: self.session = body == b'\x81\x00'; return fine + ok
            if a[3] == 1 and self.session and body[:7] == bytes.fromhex('5F460488130000') and body[7] == 0x95:
                data = self.tag.raw(body[9:9 + body[8]]); return (fine + bytes.fromhex('920100960100') + bytes((0x97, len(data))) + data if data else bytes.fromhex('C003026401')) + ok
        return b'\x6A\x81'                                                 # function not supported

def plug(monkeypatch, tag=None, **how):
    """Puts a Reader in winscard's place, with this tag on it."""
    reader = Reader(tag, **how); monkeypatch.setattr(guard_reader, 'winscard', lambda: reader)
    return reader
