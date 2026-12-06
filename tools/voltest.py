"""Test volume : radio (03 81) + volumes, une seule connexion. Trames capturees uniquement."""
import sys, time
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from wakey.config import load
from wakey.transport import RfcommTransport
from wakey import commands as c

PREVIEW_ON = bytes.fromhex("08ee00000003810c0001a627")   # capture #11989
PREVIEW_OFF = bytes.fromhex("08ee00000003810a0000")      # capture #12724

def vol_byte(t):
    resp, _ = t.request(c.frame_state())
    info = next(f.body for f in resp if f.body[:1] == b"\x00")
    return info[31]  # octet VV suppose (0e)

with RfcommTransport(load()["mac"], log=print) as t:
    print("volume (etat) avant :", vol_byte(t))
    t.request(PREVIEW_ON)
    print(time.strftime("%H:%M:%S"), "radio allumee, volume 14"); time.sleep(4)
    for v in (0x13, 0x00, 0x0e):
        t.request(c.frame_volume(v))
        print(time.strftime("%H:%M:%S"), "volume", v); time.sleep(4)
    t.request(PREVIEW_OFF)
    print(time.strftime("%H:%M:%S"), "radio eteinte")
    print("volume (etat) apres :", vol_byte(t))
