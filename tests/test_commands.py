"""Tests de wakey/commands.py : chaque trame construite doit redonner exactement les
octets capturés (captures/session-A.btsnoop, 2026-12-05). Le numéro de série de la
réponse d'état est masqué ; le reste est réel."""

import datetime as dt
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wakey import commands as c  # noqa: E402
from wakey.protocol import parse_all  # noqa: E402

SERIAL = b"XXXXXXXXXXXXXXXX".hex()
STATE_RESPONSE = parse_all(bytes.fromhex(
    # relecture depuis le Pi, 17:2x — série masquée
    "09ff0600010183" "3d00" "00302e362e30" + SERIAL + "0104 0000 2c01 000000 0ea627 06a6274c221e2336290e2986240ae551125f"
    "09ff0601010183" "2600" "011d0032dfdb5e000fea006b01000637 0f00a6270000 53656d61696e65"
    "09ff0602010183" "1f00" "011600e551125f00c9e9006b01000800 6000862400 00"
    "09ff0603010183" "2700" "011e00611ec96000f8e9006b00000719 1000a6270000 56656e6472656469"
    "09ff0604010183" "2400" "011b006716066b00af33146b0000061e 0000a6270000 416c61726d"
    "09ff0605010183" "1600" "032e22302a0501000100070000"
    .replace(" ", "")))


class FakeTransport:
    def __init__(self, responses):
        self.sent = []
        self.responses = responses

    def request(self, frame, timeout=None):
        self.sent.append(frame.hex())
        return self.responses.get(frame[5:7].hex(), []), []


class FrameTest(unittest.TestCase):
    def test_set_time(self):
        self.assertEqual(c.frame_set_time(dt.datetime(2026, 12, 5, 16, 49, 34)).hex(),
                         "08ee000000018110001a0c0510312201")
        self.assertEqual(c.frame_set_time(dt.datetime(2026, 12, 5, 16, 51, 49)).hex(),
                         "08ee000000018110001a0c0510333101")

    def test_brightness(self):
        self.assertEqual(c.frame_brightness(4).hex(), "08ee00000001820c00010400")
        self.assertEqual(c.frame_brightness(1, save=False).hex(), "08ee00000001820c00000100")
        with self.assertRaises(c.WakeyError):
            c.frame_brightness(6)

    def test_volume(self):
        for level, hx in ((0x10, "10"), (0x00, "00"), (0x1F, "1f"), (0x0E, "0e")):
            self.assertEqual(c.frame_volume(level).hex(), "08ee00000003840a00" + hx)
        with self.assertRaises(c.WakeyError):
            c.frame_volume(32)

    def test_radio(self):
        # trames capturées (#11989, #12724) et rejouées le 2026-12-05
        self.assertEqual(c.frame_radio(bytes.fromhex("a627")).hex(), "08ee00000003810c0001a627")
        self.assertEqual(c.frame_radio(None).hex(), "08ee00000003810a0000")
        self.assertEqual(c.parse_freq("101,5"), bytes.fromhex("a627"))
        self.assertEqual(c.parse_freq("93.5 MHz"), bytes.fromhex("8624"))
        self.assertEqual(c.parse_freq("87.8"), bytes.fromhex("4c22"))
        for bad in ("120", "abc", "80"):
            with self.assertRaises(c.WakeyError):
                c.parse_freq(bad)

    def test_state_request(self):
        self.assertEqual(c.frame_state().hex(), "08ee00000001830a0000")


class StateTest(unittest.TestCase):
    def setUp(self):
        self.state = c.DeviceState.parse(STATE_RESPONSE)

    def test_info(self):
        self.assertEqual((self.state.firmware, self.state.serial, self.state.brightness),
                         ("0.6.0", "XXXXXXXXXXXXXXXX", 4))

    def test_radio(self):
        # stations confirmées par l'utilisateur le 2026-12-05
        self.assertEqual((self.state.volume, c.format_freq(self.state.station), self.state.radio_on),
                         (14, "101.50 MHz", False))
        # relu radio allumée sur 87.8, volume baissé à 10 aux boutons (2026-12-05 19:17)
        info = bytearray(STATE_RESPONSE[0].body)
        info[30:34] = bytes.fromhex("010a4c22")
        st = c.DeviceState.parse([STATE_RESPONSE[0].__class__(**{**STATE_RESPONSE[0].__dict__, "body": bytes(info)})])
        self.assertEqual((st.radio_on, st.volume, c.format_freq(st.station)), (True, 10, "87.80 MHz"))
        self.assertEqual([c.format_freq(p) for p in self.state.presets],
                         ["101.50 MHz", "87.80 MHz", "89.90 MHz", "105.50 MHz", "105.10 MHz", "93.50 MHz"])

    def test_alarms(self):
        got = [(a.name, a.time, a.days_label, a.enabled, a.station) for a in self.state.alarms]
        self.assertEqual(got, [
            ("Semaine", "06:55", "lun,mar,mer,jeu", True, "101.50 MHz"),
            ("", "08:00", "sam,dim", True, "93.50 MHz"),
            ("Vendredi", "07:25", "ven", False, "101.50 MHz"),
            ("Alarm", "06:30", "une fois", False, "101.50 MHz"),
        ])
        alarm = self.state.alarms[3]
        self.assertEqual((alarm.created, alarm.modified), (0x6B061667, 0x6B1433AF))

    def test_alarm_frames_match_capture(self):
        alarms = {a.name: a for a in self.state.alarms}
        self.assertEqual(c.frame_alarm_enable(alarms["Alarm"], True).hex(), "08ee00000002840e00016716066b")
        self.assertEqual(c.frame_alarm_enable(alarms["Vendredi"], False).hex(), "08ee00000002840e0000611ec960")
        edited = alarms["Alarm"]
        edited.enabled = True  # état de l'alarme au moment de la modification capturée
        self.assertEqual(c.frame_alarm_edit(edited, 0x6B1433AF).hex(),
                         "08ee000000028921006716066b01af33146b0101061e0000a6270000416c61726d")


class NewFramesTest(unittest.TestCase):
    """Trames déduites par essais et vérifiées sur le réveil (2026-12-05/06)."""

    VOL = c.Alarm.parse(bytes.fromhex("011900f858146b00ba6e146b00000c000001" "0a030509" "566f6c"))

    def test_tone_alarm_fields(self):
        a = self.VOL
        self.assertEqual((a.is_tone, a.tone, a.snooze_count, a.snooze_minutes, a.extra),
                         (True, 10, 3, 5, 9))
        self.assertEqual((a.sound_label, a.snooze_label), ("tonalité Xylophone", "snooze 5 min x3"))

    def test_edit_frame_matches_sent(self):
        # trame envoyée à 13:34:02, acceptée (l'appli a ensuite affiché Xylophone)
        a = self.VOL
        self.assertEqual(c.frame_alarm_edit(a, 0x6B155638).hex(),
                         "08ee0000000289" "1f00" "f858146b01" "3856156b" "00010c0000010a030509566f6c")

    def test_create_and_delete(self):
        a = self.VOL
        self.assertEqual(c.frame_alarm_edit(a, 1, op=c.OP_CREATE).hex()[18:28], "f858146b00")
        self.assertEqual(c.frame_alarm_delete(a).hex(), "08ee00000002850d00f858146b")  # 13:54:29

    def test_presets_frame(self):
        stations = [bytes.fromhex(x) for x in ("a627", "4c22", "1e23", "3629", "0e29", "8624")]
        # trame qui a restauré les 6 stations (2026-12-06 16:17)
        self.assertEqual(c.frame_presets(stations).hex(), "08ee000000038315" "00a6274c221e2336290e298624")
        for bad in ([], [b""]):
            with self.assertRaises(c.WakeyError):
                c.frame_presets(bad)

    def test_sleep_frames(self):
        # capture C : Play / Stop / 30 min
        self.assertEqual(c.frame_sleep(True).hex(), "08ee00000004810b000100")
        self.assertEqual(c.frame_sleep(False).hex(), "08ee00000004810b000000")
        self.assertEqual(c.frame_sleep_duration(1800).hex(), "08ee00000004820b000807")
        self.assertEqual(c.frame_alarm_preview(10).hex(), "08ee00000002830a000a")

    def test_alarm_volume(self):
        # état relu le 2026-12-11 après 02 83 14 (n° de série remplacé)
        rec = bytes.fromhex("00302e362e30" + "30" * 16 + "010500000807000000"
                            "06a62706a6274c221e2336290e29862414e551125f")
        st = c.DeviceState.parse([types.SimpleNamespace(index=0, body=rec)])
        self.assertEqual((st.volume, st.alarm_volume, len(st.presets)), (6, 20, 6))

    def test_timer_state(self):
        info = bytearray(STATE_RESPONSE[0].body)
        info[24:30] = bytes.fromhex("00010807fb06")  # relu 2 s après Play (16:20:58)
        st = c.DeviceState.parse([STATE_RESPONSE[0].__class__(**{**STATE_RESPONSE[0].__dict__, "body": bytes(info)})])
        self.assertEqual((st.timer_running, st.timer_duration, st.timer_remaining), (True, 1800, 1787))
        self.assertEqual(self.state_default().timer_duration, 300)

    def state_default(self):
        return c.DeviceState.parse(STATE_RESPONSE)

    def test_parse_tone(self):
        self.assertEqual(c.parse_tone("10"), 10)
        self.assertEqual(c.parse_tone("xylo"), 10)
        self.assertEqual(c.parse_tone("melodie au piano"), 1)
        self.assertEqual(c.parse_tone("Mélodie"), 4)
        self.assertEqual(c.parse_tone("echos"), 7)
        for bad in ("0", "11", "zzz", "h"):
            with self.assertRaises(c.WakeyError):
                c.parse_tone(bad)


class ClientTest(unittest.TestCase):
    def test_client_sequence(self):
        enable_resp = parse_all(bytes.fromhex("09ff0000010284120001e551125fc9e9006b"))
        t = FakeTransport({"0183": STATE_RESPONSE, "0284": enable_resp})
        w = c.Wakey(t)
        weekend = c.find_alarm(w.alarms(), "2")
        w.set_alarm_enabled(weekend, True)
        w.sync_time(dt.datetime(2026, 12, 5, 16, 49, 34))
        self.assertEqual(t.sent, ["08ee00000001830a0000", "08ee00000002840e0001e551125f",
                                  "08ee000000018110001a0c0510312201"])
        self.assertEqual(weekend.modified, 0x6B00E9C9)

    def test_find_alarm(self):
        alarms = c.DeviceState.parse(STATE_RESPONSE).alarms
        self.assertEqual(c.find_alarm(alarms, "vendredi").time, "07:25")
        for bad in ("9", "inconnue"):
            with self.assertRaises(c.WakeyError):
                c.find_alarm(alarms, bad)

    def test_days(self):
        self.assertEqual(c.parse_days("lun,mar"), 0x03)
        self.assertEqual(c.parse_days("weekend"), 0x60)
        self.assertEqual(c.parse_days("une-fois"), 0)
        self.assertEqual(c.format_days(0x7F), "tous les jours")
        with self.assertRaises(c.WakeyError):
            c.parse_days("lundi,xyz")


if __name__ == "__main__":
    unittest.main()
