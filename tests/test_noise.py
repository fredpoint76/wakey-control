"""Tests de wakey/noise.py : construction des commandes sox | aplay (sans rien lancer)."""

import sys
import unittest
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wakey import noise  # noqa: E402

MAC = "AA:BB:CC:DD:EE:FF"
SOUNDS = {"pluie": PurePosixPath("/s/pluie.ogg"), "oiseaux": PurePosixPath("/s/oiseaux.ogg")}


class MixTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(noise.parse_mix("pluie=40, oiseaux=25,pink", SOUNDS),
                         [("pluie", 40), ("oiseaux", 25), ("pink", 100)])
        self.assertEqual(noise.parse_mix("pluie=0,brown=10", SOUNDS), [("brown", 10)])
        for bad in ("vent=10", "pluie=150", "pluie=x", "pluie=0", ""):
            with self.assertRaises(noise.NoiseError):
                noise.parse_mix(bad, SOUNDS)

    def test_single_color(self):
        # forme vérifiée à l'oreille sur le réveil (2026-12-06 16:46)
        self.assertEqual(noise.build_pipeline([("pink", 30)], 20, MAC),
                         "sox -q -n -t wav -r 48000 -c 2 -b 16 - synth 20 pinknoise vol 0.3"
                         " | aplay -q -D bluealsa:DEV=AA:BB:CC:DD:EE:FF,PROFILE=a2dp -")

    def test_mix(self):
        cmd = noise.build_pipeline([("pluie", 40), ("brown", 20)], 60, MAC, SOUNDS)
        self.assertTrue(cmd.startswith("sox -q -m -v 0.2 '|sox -q /s/pluie.ogg"))
        self.assertIn("repeat 60 trim 0 60", cmd)
        self.assertIn("-v 0.1 '|sox -q -n -t wav -r 48000 -c 2 -b 16 - synth 60 brownnoise'", cmd)
        self.assertIn("- trim 0 60 | aplay", cmd)
        with self.assertRaises(noise.NoiseError):
            noise.build_pipeline([("pink", 30)], 0, MAC)


if __name__ == "__main__":
    unittest.main()
