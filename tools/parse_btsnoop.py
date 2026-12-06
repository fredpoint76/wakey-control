#!/usr/bin/env python3
"""Extrait les payloads RFCOMM (et ATT/GATT) d'un journal HCI Android (btsnoop).

Bibliothèque standard uniquement. Exemples :

    python3 tools/parse_btsnoop.py btsnoop_hci.log --mac AA:BB:CC:DD:EE:FF
    python3 tools/parse_btsnoop.py btsnoop_hci.log --mac AA:BB:CC:DD:EE:FF --channel 2 --decode
    python3 tools/parse_btsnoop.py btsnoop_hci.log --csv > captures/luminosite.csv

Sens : "->" = téléphone vers appareil, "<-" = appareil vers téléphone.

Format btsnoop (RFC 1761 adapté) : en-tête "btsnoop\\0", version, datalink
(1001 = HCI sans type, 1002 = HCI UART/H4), puis des enregistrements
big-endian : orig_len, incl_len, flags, drops, timestamp (µs depuis l'an 0).
"""

from __future__ import annotations

import argparse
import datetime as dt
import struct
import sys
from dataclasses import dataclass, field

BTSNOOP_MAGIC = b"btsnoop\x00"
BTSNOOP_EPOCH_DELTA_US = 0x00DCDDB30F2F8000  # µs entre l'an 0 et 1970-01-01
_UNIX_EPOCH = dt.datetime(1970, 1, 1)

H4_COMMAND, H4_ACL, H4_SCO, H4_EVENT = 1, 2, 3, 4

PSM_RFCOMM = 0x0003
CID_SIGNALING = 0x0001
CID_ATT = 0x0004

ATT_OPCODES = {
    0x12: "write-req",
    0x52: "write-cmd",
    0x1B: "notify",
    0x1D: "indicate",
}

TO_DEVICE, FROM_DEVICE = "->", "<-"


# --------------------------------------------------------------------------
# CRC RFCOMM (TS 07.10) — sert à valider les trames, surtout en mode --guess
# --------------------------------------------------------------------------
def _make_crc_table() -> list[int]:
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ 0xE0 if crc & 1 else crc >> 1
        table.append(crc)
    return table


_CRC_TABLE = _make_crc_table()


def rfcomm_fcs(data: bytes) -> int:
    crc = 0xFF
    for b in data:
        crc = _CRC_TABLE[crc ^ b]
    return 0xFF - crc


# --------------------------------------------------------------------------
# Lecture btsnoop
# --------------------------------------------------------------------------
class BtsnoopError(ValueError):
    pass


@dataclass
class Record:
    index: int
    timestamp: dt.datetime
    sent: bool  # True = émis par l'hôte (le téléphone)
    ptype: int  # type H4
    data: bytes  # sans l'octet de type
    truncated: bool


def read_btsnoop(path: str):
    with open(path, "rb") as f:
        header = f.read(16)
        if len(header) < 16 or header[:8] != BTSNOOP_MAGIC:
            raise BtsnoopError(f"{path} n'est pas un fichier btsnoop")
        _version, datalink = struct.unpack(">II", header[8:16])
        if datalink not in (1001, 1002):
            raise BtsnoopError(f"datalink {datalink} non géré (attendu 1001 ou 1002)")
        index = 0
        while True:
            rec_hdr = f.read(24)
            if len(rec_hdr) < 24:
                return
            orig_len, incl_len, flags, _drops, ts = struct.unpack(">IIIIq", rec_hdr)
            raw = f.read(incl_len)
            if len(raw) < incl_len:
                return
            index += 1
            sent = not (flags & 0x01)
            is_cmd_evt = bool(flags & 0x02)
            if datalink == 1002:
                if not raw:
                    continue
                ptype, data = raw[0], raw[1:]
            else:
                if is_cmd_evt:
                    ptype = H4_COMMAND if sent else H4_EVENT
                else:
                    ptype = H4_ACL
                data = raw
            # Android écrit l'heure locale du téléphone : pas de conversion de fuseau.
            stamp = _UNIX_EPOCH + dt.timedelta(microseconds=ts - BTSNOOP_EPOCH_DELTA_US)
            yield Record(index, stamp, sent, ptype, data, incl_len < orig_len)


# --------------------------------------------------------------------------
# Décodage
# --------------------------------------------------------------------------
@dataclass
class Message:
    index: int
    timestamp: dt.datetime
    mac: str
    direction: str
    kind: str  # "rfcomm" ou "att"
    channel: int  # canal RFCOMM ou handle ATT
    detail: str
    payload: bytes


def fmt_mac(le_bytes: bytes) -> str:
    return ":".join(f"{b:02X}" for b in reversed(le_bytes))


@dataclass
class Parser:
    guess: bool = False
    handles: dict[int, str] = field(default_factory=dict)
    # (handle, sens) -> fragments L2CAP en cours
    partial: dict[tuple[int, bool], bytearray] = field(default_factory=dict)
    # (handle, sent, cid) des canaux L2CAP portant du RFCOMM
    rfcomm_cids: set[tuple[int, bool, int]] = field(default_factory=set)
    # (handle, id de signalisation) -> PSM demandé
    pending_conn: dict[tuple[int, int], int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    truncated_seen: bool = False

    def feed(self, rec: Record):
        if rec.truncated and rec.ptype == H4_ACL:
            self.truncated_seen = True
        if rec.ptype == H4_EVENT:
            self._event(rec.data)
        elif rec.ptype == H4_ACL:
            yield from self._acl(rec)

    # -- événements HCI : associer handle de connexion et adresse -----------
    def _event(self, data: bytes):
        if len(data) < 2:
            return
        code, plen = data[0], data[1]
        p = data[2 : 2 + plen]
        if code == 0x03 and len(p) >= 9 and p[0] == 0:  # Connection Complete
            handle = struct.unpack_from("<H", p, 1)[0] & 0x0FFF
            self.handles[handle] = fmt_mac(p[3:9])
        elif code == 0x05 and len(p) >= 3:  # Disconnection Complete
            handle = struct.unpack_from("<H", p, 1)[0] & 0x0FFF
            self.handles.pop(handle, None)
            self.rfcomm_cids = {k for k in self.rfcomm_cids if k[0] != handle}
        elif code == 0x3E and p:  # LE Meta
            sub = p[0]
            if sub in (0x01, 0x0A, 0x29) and len(p) >= 11 and p[1] == 0:
                handle = struct.unpack_from("<H", p, 2)[0] & 0x0FFF
                self.handles[handle] = fmt_mac(p[6:12])

    # -- ACL + réassemblage L2CAP --------------------------------------------
    def _acl(self, rec: Record):
        d = rec.data
        if len(d) < 4:
            return
        hf, length = struct.unpack_from("<HH", d, 0)
        handle, pb = hf & 0x0FFF, (hf >> 12) & 0x3
        frag = d[4 : 4 + length]
        key = (handle, rec.sent)
        if pb == 0b01:  # fragment de continuation
            buf = self.partial.get(key)
            if buf is None:
                return
            buf.extend(frag)
        else:  # début de trame L2CAP
            buf = bytearray(frag)
            self.partial[key] = buf
        if len(buf) < 4:
            return
        l2len, cid = struct.unpack_from("<HH", buf, 0)
        if len(buf) < 4 + l2len:
            return  # attendre la suite
        pdu = bytes(buf[4 : 4 + l2len])
        del self.partial[key]
        yield from self._l2cap(rec, handle, cid, pdu)

    def _l2cap(self, rec: Record, handle: int, cid: int, pdu: bytes):
        if cid == CID_SIGNALING:
            self._signaling(handle, rec.sent, pdu)
            return
        mac = self.handles.get(handle, f"handle-0x{handle:03X}")
        direction = TO_DEVICE if rec.sent else FROM_DEVICE
        if cid == CID_ATT:
            msg = self._att(pdu)
            if msg:
                att_handle, detail, value = msg
                yield Message(rec.index, rec.timestamp, mac, direction, "att",
                              att_handle, detail, value)
            return
        if (handle, rec.sent, cid) in self.rfcomm_cids or (self.guess and cid >= 0x40):
            frame = parse_rfcomm(pdu, check_fcs=self.guess)
            if frame and frame[0] != 0 and frame[2]:  # canal ≠ multiplexeur, données présentes
                channel, detail, payload = frame
                yield Message(rec.index, rec.timestamp, mac, direction, "rfcomm",
                              channel, detail, payload)

    def _signaling(self, handle: int, sent: bool, pdu: bytes):
        pos = 0
        while pos + 4 <= len(pdu):
            code, ident, clen = pdu[pos], pdu[pos + 1], struct.unpack_from("<H", pdu, pos + 2)[0]
            body = pdu[pos + 4 : pos + 4 + clen]
            if code == 0x02 and len(body) >= 4:  # Connection Request
                psm = struct.unpack_from("<H", body, 0)[0]
                self.pending_conn[(handle, ident)] = psm
            elif code == 0x03 and len(body) >= 8:  # Connection Response
                dcid, scid, result = struct.unpack_from("<HHH", body, 0)
                psm = self.pending_conn.pop((handle, ident), None)
                if result == 0 and psm == PSM_RFCOMM:
                    # La réponse est émise par le répondeur (sens `sent`).
                    # DCID = CID local du répondeur : les données qui lui sont
                    # envoyées (sens opposé) utilisent ce CID. SCID = CID du
                    # demandeur : les données émises par le répondeur l'utilisent.
                    self.rfcomm_cids.add((handle, not sent, dcid))
                    self.rfcomm_cids.add((handle, sent, scid))
                elif result == 1:  # en attente : garder la demande
                    self.pending_conn[(handle, ident)] = psm
            pos += 4 + clen

    @staticmethod
    def _att(pdu: bytes):
        if len(pdu) < 3 or pdu[0] not in ATT_OPCODES:
            return None
        return struct.unpack_from("<H", pdu, 1)[0], ATT_OPCODES[pdu[0]], pdu[3:]


def parse_rfcomm(pdu: bytes, check_fcs: bool = False):
    """Renvoie (canal, détail, payload) pour une trame UIH, sinon None."""
    if len(pdu) < 4:
        return None
    addr, ctrl = pdu[0], pdu[1]
    if not addr & 0x01:
        return None
    if ctrl & ~0x10 != 0xEF:  # UIH (bit P/F ignoré)
        return None
    dlci = addr >> 2
    pos = 2
    b = pdu[pos]
    if b & 0x01:
        length, pos = b >> 1, pos + 1
    else:
        if len(pdu) < 5:
            return None
        length, pos = (b >> 1) | (pdu[pos + 1] << 7), pos + 2
    detail = "uih"
    if ctrl & 0x10 and dlci != 0:  # UIH + P/F : un octet de crédits précède les données
        if pos >= len(pdu):
            return None
        detail = f"uih credits={pdu[pos]}"
        pos += 1
    payload = pdu[pos : pos + length]
    if len(payload) != length:
        return None
    if check_fcs:
        if pos + length >= len(pdu) or pdu[pos + length] != rfcomm_fcs(pdu[:2]):
            return None
    return dlci >> 1, detail, payload


# --------------------------------------------------------------------------
# Framing du Wakey (confirmé sur captures/session-A.btsnoop, 96 trames)
# --------------------------------------------------------------------------
OUT_HEADER = bytes.fromhex("08ee000000")


def soundcore_frames(payload: bytes):
    """Découpe un flux selon le framing constaté sur le Wakey :
    en-tête 5 o | commande 2 o | longueur u16 LE (trame entière) | corps. Pas de checksum.
    En-tête sortant : 08 ee 00 00 00. Entrant : 09 ff NN II 01 (NN fragments, index II).
    Renvoie une liste de chaînes descriptives."""
    out = []
    pos = 0
    while pos + 9 <= len(payload):
        hdr = payload[pos : pos + 5]
        if hdr == OUT_HEADER:
            label = "out"
        elif hdr[:2] == bytes.fromhex("09ff") and hdr[4] == 0x01:
            label = "in" if hdr[2] == 0 else f"in frag {hdr[3] + 1}/{hdr[2]}"
        else:
            out.append(f"? octets non reconnus à l'offset {pos}")
            break
        cmd = payload[pos + 5 : pos + 7]
        length = struct.unpack_from("<H", payload, pos + 7)[0]
        if length < 9 or pos + length > len(payload):
            out.append(f"{label} cmd={cmd.hex()} longueur={length} incohérente")
            break
        body = payload[pos + 9 : pos + length]
        out.append(f"{label} cmd={cmd.hex()} len={length} corps={body.hex(' ') or '-'}")
        pos += length
    if pos < len(payload) and (not out or not out[-1].startswith("?")):
        out.append(f"? {len(payload) - pos} octet(s) en trop après la dernière trame")
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("file", help="fichier btsnoop_hci.log")
    ap.add_argument("--mac", help="ne garder que cet appareil (AA:BB:CC:DD:EE:FF)")
    ap.add_argument("--channel", type=int, help="ne garder que ce canal RFCOMM")
    ap.add_argument("--kind", choices=("rfcomm", "att", "all"), default="all")
    ap.add_argument("--decode", action="store_true",
                    help="découper selon le framing du Wakey (en-tête, commande, longueur)")
    ap.add_argument("--guess", action="store_true",
                    help="capture commencée après la connexion : deviner les canaux "
                         "RFCOMM (trames UIH avec FCS valide)")
    ap.add_argument("--csv", action="store_true", help="sortie CSV")
    args = ap.parse_args(argv)

    mac_filter = args.mac.upper() if args.mac else None
    parser = Parser(guess=args.guess)
    count = 0
    if args.csv:
        print("index,time,mac,direction,kind,channel,detail,hex")
    try:
        for rec in read_btsnoop(args.file):
            for m in parser.feed(rec):
                if mac_filter and m.mac != mac_filter:
                    continue
                if args.kind != "all" and m.kind != args.kind:
                    continue
                if args.channel is not None and (m.kind != "rfcomm" or m.channel != args.channel):
                    continue
                count += 1
                t = m.timestamp.strftime("%H:%M:%S.%f")[:-3]
                ch = f"ch{m.channel}" if m.kind == "rfcomm" else f"h0x{m.channel:04x}"
                if args.csv:
                    print(f"{m.index},{t},{m.mac},{'out' if m.direction == TO_DEVICE else 'in'},"
                          f"{m.kind},{m.channel},{m.detail},{m.payload.hex()}")
                    continue
                arrow = "tel->dev" if m.direction == TO_DEVICE else "tel<-dev"
                print(f"#{m.index:<6} {t} {m.mac} {arrow} {m.kind}:{ch:<7} "
                      f"[{len(m.payload):3}] {m.payload.hex(' ')}")
                if args.decode:
                    for line in soundcore_frames(m.payload):
                        print(f"{'':>8}=> {line}")
    except BrokenPipeError:
        return 0
    except (BtsnoopError, OSError) as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 2

    if parser.truncated_seen:
        print("ATTENTION : paquets ACL tronqués. Sur Android, choisir le journal HCI "
              "« Activé » et non « Filtré ».", file=sys.stderr)
    if count == 0:
        hint = "" if args.guess else " Si la capture a commencé après la connexion, réessayer avec --guess."
        print(f"Aucun message trouvé.{hint}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
