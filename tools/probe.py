"""Sonde : envoie des trames (même non capturées) et affiche TOUT ce que le réveil
renvoie pendant quelques secondes. Sert aux essais de déduction du protocole.

    python tools/probe.py 08ee000000...            # une ou plusieurs trames
    python tools/probe.py --cmd 0381 --body 0200   # construit la trame
    python tools/probe.py --state                  # état brut (sauvegarde)
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wakey import commands as c  # noqa: E402
from wakey.config import load  # noqa: E402
from wakey.protocol import build  # noqa: E402
from wakey.transport import RfcommTransport, TransportError  # noqa: E402


def dump_state(t):
    resp, _ = t.request(c.frame_state())
    for f in resp:
        print(f"  état {f.index}: {f.body.hex(' ')}")
    st = c.DeviceState.parse(resp)
    print(f"  -> {len(st.alarms)} alarmes, volume {st.volume}, radio "
          f"{c.format_freq(st.station)} {'on' if st.radio_on else 'off'}")
    for i, a in enumerate(st.alarms, 1):
        print(f"     {i}. {a.time} {'on ' if a.enabled else 'off'} {a.days_label:<16} {a.name!r} "
              f"id={a.created:08x}")
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("frames", nargs="*")
    ap.add_argument("--cmd")
    ap.add_argument("--body", default="")
    ap.add_argument("--listen", type=float, default=3.0)
    ap.add_argument("--state", action="store_true", help="relire l'état avant et après")
    a = ap.parse_args()
    frames = [bytes.fromhex(f) for f in a.frames]
    if a.cmd:
        frames.append(build(a.cmd, bytes.fromhex(a.body)))
    with RfcommTransport(load()["mac"]) as t:
        if a.state:
            print("avant :")
            dump_state(t)
        for fr in frames:
            print(f"{time.strftime('%H:%M:%S')} envoi {fr.hex(' ')}")
            t.send(fr)
            try:
                for got in t.listen(a.listen):
                    print(f"  reçu {got}")
            except TransportError as e:
                print(f"  !! {e}")
                return
        if a.state:
            print("après :")
            dump_state(t)


if __name__ == "__main__":
    main()
