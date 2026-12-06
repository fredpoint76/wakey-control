"""Tests de tools/parse_btsnoop.py sur une capture btsnoop synthétique.

Les trames Soundcore utilisées ici sont fabriquées pour tester le parseur :
ce ne sont PAS des trames du Wakey.
Lancer : python -m pytest tests  (ou python -m unittest discover tests)
"""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import parse_btsnoop as pb  # noqa: E402

WAKEY = "AA:BB:CC:DD:EE:FF"
BLE_DEV = "D3:BB:CC:DD:EE:FF"
T0_US = pb.BTSNOOP_EPOCH_DELTA_US + 1_765_000_000 * 1_000_000


def mac_le(mac: str) -> bytes:
    return bytes(reversed(bytes.fromhex(mac.replace(":", ""))))


def record(ptype: int, data: bytes, sent: bool, i: int) -> bytes:
    flags = (0 if sent else 1) | (2 if ptype in (pb.H4_COMMAND, pb.H4_EVENT) else 0)
    raw = bytes([ptype]) + data
    return struct.pack(">IIIIq", len(raw), len(raw), flags, 0, T0_US + i * 1000) + raw


def event(code: int, params: bytes) -> bytes:
    return bytes([code, len(params)]) + params


def acl(handle: int, payload: bytes, pb_flag: int = 0b10) -> bytes:
    return struct.pack("<HH", handle | (pb_flag << 12), len(payload)) + payload


def l2cap(cid: int, pdu: bytes) -> bytes:
    return struct.pack("<HH", len(pdu), cid) + pdu


def rfcomm_uih(dlci: int, payload: bytes, credits: int | None = None, cr: int = 1) -> bytes:
    addr = (dlci << 2) | (cr << 1) | 1
    ctrl = 0xFF if credits is not None else 0xEF
    if len(payload) < 128:
        length = bytes([(len(payload) << 1) | 1])
    else:
        length = bytes([(len(payload) << 1) & 0xFE, len(payload) >> 7])
    head = bytes([addr, ctrl])
    extra = bytes([credits]) if credits is not None else b""
    return head + length + extra + payload + bytes([pb.rfcomm_fcs(head)])


def soundcore(direction: str, cmd: bytes, body: bytes) -> bytes:
    hdr = bytes.fromhex("08ee000000" if direction == "out" else "09ff000001")
    length = 5 + 2 + 2 + len(body) + 1
    frame = hdr + cmd + struct.pack("<H", length) + body
    return frame + bytes([sum(frame) & 0xFF])


OUT_FRAME = soundcore("out", bytes.fromhex("0181"), bytes(range(40)))  # 50 octets
IN_FRAME = soundcore("in", bytes.fromhex("0181"), b"\x01")


def build_capture(include_signaling: bool = True) -> bytes:
    h, ble_h = 0x0001, 0x0040
    recs = []
    i = 0

    def add(ptype, data, sent):
        nonlocal i
        i += 1
        recs.append(record(ptype, data, sent, i))

    # Connexion BR/EDR avec le Wakey
    add(pb.H4_EVENT, event(0x03, b"\x00" + struct.pack("<H", h) + mac_le(WAKEY) + b"\x01\x00"), False)
    if include_signaling:
        # téléphone : Connection Request PSM 3, SCID 0x0041
        add(pb.H4_ACL, acl(h, l2cap(1, bytes([0x02, 0x05]) + struct.pack("<HHH", 4, 3, 0x0041))), True)
        # réveil : Connection Response DCID 0x0050, SCID 0x0041, succès
        add(pb.H4_ACL, acl(h, l2cap(1, bytes([0x03, 0x05]) + struct.pack("<HHHHH", 8, 0x0050, 0x0041, 0, 0))), False)
    # SABM sur DLCI 4 : doit être ignoré (pas une UIH)
    sabm_head = bytes([(4 << 2) | 3, 0x3F])
    add(pb.H4_ACL, acl(h, l2cap(0x0050, sabm_head + b"\x01" + bytes([pb.rfcomm_fcs(sabm_head + b"\x01")]))), True)
    # Trame téléphone -> réveil, canal 2 (DLCI 4), coupée en deux fragments ACL
    pdu = l2cap(0x0050, rfcomm_uih(4, OUT_FRAME))
    add(pb.H4_ACL, acl(h, pdu[:20], 0b10), True)
    add(pb.H4_ACL, acl(h, pdu[20:], 0b01), True)
    # Réponse réveil -> téléphone avec octet de crédits
    add(pb.H4_ACL, acl(h, l2cap(0x0041, rfcomm_uih(4, IN_FRAME, credits=3, cr=0))), False)
    # Connexion BLE + notification ATT
    le = b"\x01" + b"\x00" + struct.pack("<H", ble_h) + b"\x00\x01" + mac_le(BLE_DEV) + bytes(6)
    add(pb.H4_EVENT, event(0x3E, le), False)
    add(pb.H4_ACL, acl(ble_h, l2cap(4, b"\x1b" + struct.pack("<H", 0x002A) + b"\xca\xfe")), False)

    header = pb.BTSNOOP_MAGIC + struct.pack(">II", 1, 1002)
    return header + b"".join(recs)


class ParseBtsnoopTest(unittest.TestCase):
    def parse(self, blob: bytes, guess=False):
        with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as f:
            f.write(blob)
            path = f.name
        try:
            parser = pb.Parser(guess=guess)
            return [m for rec in pb.read_btsnoop(path) for m in parser.feed(rec)]
        finally:
            Path(path).unlink()

    def test_rfcomm_with_signaling(self):
        msgs = [m for m in self.parse(build_capture()) if m.kind == "rfcomm"]
        self.assertEqual(len(msgs), 2)
        out, inc = msgs
        self.assertEqual((out.mac, out.direction, out.channel), (WAKEY, pb.TO_DEVICE, 2))
        self.assertEqual(out.payload, OUT_FRAME)  # réassemblage des 2 fragments
        self.assertEqual((inc.direction, inc.channel, inc.payload), (pb.FROM_DEVICE, 2, IN_FRAME))
        self.assertIn("credits=3", inc.detail)

    def test_guess_mode_without_signaling(self):
        self.assertEqual([m for m in self.parse(build_capture(False)) if m.kind == "rfcomm"], [])
        msgs = [m for m in self.parse(build_capture(False), guess=True) if m.kind == "rfcomm"]
        self.assertEqual([m.payload for m in msgs], [OUT_FRAME, IN_FRAME])

    def test_att_notification(self):
        att = [m for m in self.parse(build_capture()) if m.kind == "att"]
        self.assertEqual(len(att), 1)
        self.assertEqual((att[0].mac, att[0].channel, att[0].detail, att[0].payload),
                         (BLE_DEV, 0x002A, "notify", b"\xca\xfe"))

    def test_wakey_decoding_real_frames(self):
        # Trames réelles du Wakey, captures/session-A.btsnoop (2026-12-05)
        set_time = bytes.fromhex("08ee000000018110001a0c0510312201")  # 16:49:34
        ack = bytes.fromhex("09ff000001018109 00".replace(" ", ""))
        frag = bytes.fromhex("09ff0605010183160003 2e22302a0501000100070000".replace(" ", ""))
        self.assertEqual(pb.soundcore_frames(set_time),
                         ["out cmd=0181 len=16 corps=1a 0c 05 10 31 22 01"])
        self.assertEqual(pb.soundcore_frames(ack + frag), [
            "in cmd=0181 len=9 corps=-",
            "in frag 6/6 cmd=0183 len=22 corps=03 2e 22 30 2a 05 01 00 01 00 07 00 00",
        ])
        self.assertTrue(pb.soundcore_frames(b"\xaa" * 12)[0].startswith("?"))
        self.assertTrue(pb.soundcore_frames(set_time + b"\x00")[-1].startswith("? 1 octet"))

    def test_rejects_non_btsnoop(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"not a capture")
            path = f.name
        try:
            with self.assertRaises(ValueError):
                list(pb.read_btsnoop(path))
        finally:
            Path(path).unlink()


if __name__ == "__main__":
    unittest.main()
