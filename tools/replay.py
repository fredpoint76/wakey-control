#!/usr/bin/env python3
"""Rejoue vers le Wakey des trames capturées (étape 2).

Seules les trames déjà vues dans une capture sont envoyées. Les autres sont
refusées, sauf avec --force.

    python3 tools/replay.py state
    python3 tools/replay.py send brightness-1
    python3 tools/replay.py send brightness-5 brightness-commit-4
    python3 tools/replay.py raw 08ee00000001820c00000300
    python3 tools/replay.py list
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wakey.protocol import parse_all  # noqa: E402
from wakey.transport import RfcommTransport, TransportError  # noqa: E402

DEFAULT_MAC = "AA:BB:CC:DD:EE:FF"

# Trames copiées octet pour octet de captures/session-A.btsnoop
CAPTURED = {
    "state": "08ee00000001830a0000",               # 16:49:33, demande d'état
    "brightness-1": "08ee00000001820c00000100",    # 16:50:23
    "brightness-2": "08ee00000001820c00000200",    # 16:50:48
    "brightness-3": "08ee00000001820c00000300",    # 16:50:12
    "brightness-4": "08ee00000001820c00000400",    # 16:51:11
    "brightness-5": "08ee00000001820c00000500",    # 16:50:14
    "brightness-commit-4": "08ee00000001820c00010400",  # 16:52:12
    "brightness-commit-5": "08ee00000001820c00010500",  # 16:51:34
}
CAPTURED_HEX = set(CAPTURED.values())


def describe_state(frames) -> list[str]:
    """Résumé lisible de la réponse 01 83 (voir docs/protocol.md)."""
    out = []
    for f in frames:
        b = f.body
        if not b:
            continue
        if b[0] == 0x00 and len(b) >= 24:
            fw = b[1:6].decode("ascii", "replace")
            serial = b[6:22].decode("ascii", "replace")
            out.append(f"infos : firmware {fw}, série {serial}, réglage 01 82 = {b[22]:02x} {b[23]:02x}")
        elif b[0] == 0x01 and len(b) >= 22:
            hh, mm, days, en = b[14], b[15], b[16], b[12]
            name = b[22:].decode("ascii", "replace") or "(sans nom)"
            out.append(f"alarme {name!r} {hh:02d}:{mm:02d} jours=0x{days:02x} "
                       f"{'activée' if en else 'désactivée'} sonnerie={b[18:20].hex()}")
        else:
            out.append(f"enregistrement type {b[0]:02x} : {b.hex(' ')}")
    return out


def run(transport: RfcommTransport, frames_hex: list[str], listen: float) -> int:
    for hx in frames_hex:
        frame = bytes.fromhex(hx)
        print(f"envoi  {parse_all(frame)[0]}")
        try:
            response, others = transport.request(frame)
        except TransportError as e:
            print(f"ERREUR : {e}")
            return 1
        for f in others:
            print(f"notif  {f}")
        for f in response:
            print(f"reçu   {f}")
        if frame[5:7] == b"\x01\x83":
            for line in describe_state(response):
                print(f"       {line}")
        time.sleep(0.3)
    if listen:
        print(f"écoute {listen:.0f} s…")
        for f in transport.listen(listen):
            print(f"notif  {f}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Rejeu de trames capturées vers le Wakey")
    ap.add_argument("--mac", default=DEFAULT_MAC)
    ap.add_argument("--channel", type=int, default=2)
    ap.add_argument("--listen", type=float, default=0, help="écouter N s après l'envoi")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="lister les trames capturées disponibles")
    sub.add_parser("state", help="lire l'état (lecture seule)")
    p_send = sub.add_parser("send", help="envoyer des trames capturées par leur nom")
    p_send.add_argument("names", nargs="+", choices=sorted(CAPTURED))
    p_raw = sub.add_parser("raw", help="envoyer une trame en hexa")
    p_raw.add_argument("hex", nargs="+")
    p_raw.add_argument("--force", action="store_true",
                       help="autoriser une trame jamais capturée (déconseillé)")
    args = ap.parse_args(argv)

    if args.action == "list":
        for name, hx in CAPTURED.items():
            print(f"{name:22} {hx}")
        return 0
    if args.action == "state":
        frames_hex = [CAPTURED["state"]]
    elif args.action == "send":
        frames_hex = [CAPTURED[n] for n in args.names]
    else:
        frames_hex = ["".join(h.split()).lower() for h in args.hex]
        for hx in frames_hex:
            parse_all(bytes.fromhex(hx))  # vérifie le format
            if hx not in CAPTURED_HEX and not args.force:
                print(f"refusé : {hx} n'a jamais été capturée (utiliser --force en connaissance de cause)")
                return 2

    try:
        with RfcommTransport(args.mac, args.channel) as t:
            return run(t, frames_hex, args.listen)
    except TransportError as e:
        print(f"ERREUR : {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
