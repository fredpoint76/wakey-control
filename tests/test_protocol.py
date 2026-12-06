"""Tests de wakey/protocol.py avec les trames réelles de captures/session-A.btsnoop."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from wakey import protocol as p  # noqa: E402
import replay  # noqa: E402


class ProtocolTest(unittest.TestCase):
    def test_build_matches_captured_frames(self):
        self.assertEqual(p.build("0181", bytes.fromhex("1a0c0510312201")).hex(),
                         "08ee000000018110001a0c0510312201")
        self.assertEqual(p.build("0183", b"\x00").hex(), replay.CAPTURED["state"])
        for n in range(1, 6):
            self.assertEqual(p.build("0182", bytes([0, n, 0])).hex(), replay.CAPTURED[f"brightness-{n}"])
        self.assertEqual(p.build("0184").hex(), "08ee0000000184" + "0900")

    def test_parse_fragmented_state(self):
        data = bytes.fromhex(
            "09ff0605010183160003 2e22302a0501000100070000"
            "09ff000001018109 00".replace(" ", ""))
        frag, ack = p.parse_all(data)
        self.assertFalse(frag.outbound)
        self.assertEqual((frag.cmd_hex, frag.fragments, frag.index), ("0183", 6, 5))
        self.assertEqual(frag.body[0], 0x03)
        self.assertEqual((ack.cmd_hex, ack.body, ack.fragments), ("0181", b"", 0))

    def test_parse_incomplete_and_invalid(self):
        self.assertEqual(p.parse_one(bytes.fromhex("08ee00000001830a00")), (None, 0))
        with self.assertRaises(p.ProtocolError):
            p.parse_one(b"\xaa" * 10)

    def test_describe_alarm_record(self):
        body = bytes.fromhex("011e00611ec96000f8e9006b0100071910 00a6270000".replace(" ", "")) + b"Vendredi"
        frame = p.Frame(False, b"\x01\x83", body, 6, 3)
        self.assertEqual(replay.describe_state([frame]),
                         ["alarme 'Vendredi' 07:25 jours=0x10 activée sonnerie=a627"])


if __name__ == "__main__":
    unittest.main()
