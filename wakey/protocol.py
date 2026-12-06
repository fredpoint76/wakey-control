"""Framing des trames du Soundcore Wakey (A3300).

Confirmé sur captures/session-A.btsnoop (voir docs/protocol.md) :

    sortant : 08 ee 00 00 00 | cmd(2) | longueur u16 LE (trame entière) | corps
    entrant : 09 ff NN II 01 | cmd(2) | longueur u16 LE                 | corps

NN = nombre de fragments (0 = trame seule), II = index du fragment. Pas de checksum.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

OUT_HEADER = bytes.fromhex("08ee000000")
IN_PREFIX = bytes.fromhex("09ff")
HEADER_LEN = 9


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True)
class Frame:
    outbound: bool
    cmd: bytes  # 2 octets
    body: bytes
    fragments: int = 0  # NN, entrant seulement
    index: int = 0  # II, entrant seulement

    @property
    def cmd_hex(self) -> str:
        return self.cmd.hex()

    def __str__(self) -> str:
        arrow = "->" if self.outbound else "<-"
        frag = f" frag {self.index + 1}/{self.fragments}" if self.fragments else ""
        return f"{arrow} {self.cmd_hex}{frag} [{len(self.body)}] {self.body.hex(' ') or '-'}"


def build(cmd: bytes | str, body: bytes = b"") -> bytes:
    """Construit une trame sortante (téléphone/Pi -> réveil)."""
    if isinstance(cmd, str):
        cmd = bytes.fromhex(cmd)
    if len(cmd) != 2:
        raise ProtocolError("la commande fait 2 octets")
    length = HEADER_LEN + len(body)
    return OUT_HEADER + cmd + struct.pack("<H", length) + body


def parse_one(data: bytes) -> tuple[Frame | None, int]:
    """Lit une trame au début de `data`.

    Renvoie (trame, octets consommés), ou (None, 0) s'il manque des octets.
    Lève ProtocolError si l'en-tête est invalide."""
    if len(data) < HEADER_LEN:
        return None, 0
    hdr = data[:5]
    if hdr == OUT_HEADER:
        outbound, fragments, index = True, 0, 0
    elif hdr[:2] == IN_PREFIX and hdr[4] == 0x01:
        outbound, fragments, index = False, hdr[2], hdr[3]
    else:
        raise ProtocolError(f"en-tête inconnu : {hdr.hex(' ')}")
    length = struct.unpack_from("<H", data, 7)[0]
    if length < HEADER_LEN:
        raise ProtocolError(f"longueur invalide : {length}")
    if len(data) < length:
        return None, 0
    return Frame(outbound, bytes(data[5:7]), bytes(data[HEADER_LEN:length]), fragments, index), length


def parse_all(data: bytes) -> list[Frame]:
    """Découpe un tampon complet en trames ; erreur s'il reste des octets."""
    frames, pos = [], 0
    while pos < len(data):
        frame, used = parse_one(data[pos:])
        if frame is None:
            raise ProtocolError(f"trame incomplète à l'offset {pos}")
        frames.append(frame)
        pos += used
    return frames
