"""Connexion RFCOMM au Wakey (socket Bluetooth natif de Linux, sans dépendance)."""

from __future__ import annotations

import socket
import time

from .protocol import Frame, ProtocolError, parse_one

DEFAULT_CHANNEL = 2  # SPP propriétaire, UUID 0cf12d31-...-d6832e7b3300 (SDP)


class TransportError(OSError):
    pass


class RfcommTransport:
    def __init__(self, mac: str, channel: int = DEFAULT_CHANNEL, timeout: float = 5.0, log=None):
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise TransportError("ce Python n'a pas de support Bluetooth (Linux requis)")
        self.mac = mac.upper()
        self.channel = channel
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buf = bytearray()
        self.log = log  # callable(str) pour afficher les trames (--verbose)

    # -- connexion -----------------------------------------------------------
    def connect(self, retries: int = 2, delay: float = 2.0) -> None:
        last: OSError | None = None
        for attempt in range(retries + 1):
            sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            sock.settimeout(self.timeout)
            try:
                sock.connect((self.mac, self.channel))
                self._sock = sock
                self._buf.clear()
                return
            except OSError as e:
                sock.close()
                last = e
                if attempt < retries:
                    time.sleep(delay)
        raise TransportError(
            f"connexion RFCOMM {self.mac} canal {self.channel} impossible : {last}. "
            "Le téléphone est-il encore connecté au réveil ?"
        ) from last

    def close(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- échanges ------------------------------------------------------------
    def send(self, frame: bytes) -> None:
        if not self._sock:
            raise TransportError("non connecté")
        if self.log:
            self.log(f"envoi {frame.hex(' ')}")
        self._sock.sendall(frame)

    def read_frame(self, timeout: float | None = None) -> Frame | None:
        """Renvoie la prochaine trame reçue, ou None si rien n'arrive avant le délai."""
        if not self._sock:
            raise TransportError("non connecté")
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            frame, used = parse_one(bytes(self._buf))
            if frame is not None:
                del self._buf[:used]
                if self.log:
                    self.log(f"reçu  {frame}")
                return frame
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self._sock.settimeout(remaining)
            try:
                chunk = self._sock.recv(1024)
            except socket.timeout:
                return None
            if not chunk:
                raise TransportError("connexion fermée par le réveil")
            self._buf.extend(chunk)

    def request(self, frame: bytes, timeout: float | None = None) -> tuple[list[Frame], list[Frame]]:
        """Envoie une trame et attend la réponse de même commande.

        Renvoie (réponse, autres) : `réponse` regroupe tous les fragments de la
        réponse ; `autres` contient les notifications reçues entre-temps."""
        cmd = frame[5:7]
        self.send(frame)
        response: list[Frame] = []
        others: list[Frame] = []
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TransportError(f"pas de réponse complète à la commande {cmd.hex()}")
            got = self.read_frame(remaining)
            if got is None:
                continue
            if got.cmd != cmd:
                others.append(got)
                continue
            response.append(got)
            if got.fragments == 0 or len(response) >= got.fragments:
                return response, others

    def listen(self, seconds: float) -> list[Frame]:
        """Collecte les trames spontanées pendant `seconds`."""
        frames = []
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            got = self.read_frame(left)
            if got:
                frames.append(got)
        return frames


__all__ = ["RfcommTransport", "TransportError", "ProtocolError", "DEFAULT_CHANNEL"]
