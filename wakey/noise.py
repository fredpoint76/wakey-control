"""Bruit blanc : son mixé par sox et envoyé au réveil en A2DP via BlueALSA.

Le réveil ne mixe rien lui-même (l'appli le fait sur le téléphone) et ne coupe pas le
flux à la fin de son minuteur : c'est donc la durée du flux sox qui fait foi.
Voir docs/streaming.md.
"""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from pathlib import Path

COLORS = ("white", "pink", "brown")
SOUND_EXT = (".ogg", ".mp3", ".wav", ".flac", ".opus")
RATE, CHANNELS = 48000, 2  # format annoncé par BlueALSA pour le réveil (SBC 48 kHz stéréo)


class NoiseError(RuntimeError):
    pass


def sounds_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "wakey" / "sounds"


def state_file() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "wakey-noise.pid"


def available_sounds(folder: Path | None = None) -> dict[str, Path]:
    folder = folder or sounds_dir()
    if not folder.is_dir():
        return {}
    return {p.stem.lower(): p for p in sorted(folder.iterdir()) if p.suffix.lower() in SOUND_EXT}


def parse_mix(text: str, sounds: dict[str, Path]) -> list[tuple[str, int]]:
    """« pluie=40,oiseaux=25,pink=10 » -> [(nom, %)…]. Les couleurs sont synthétisées."""
    mix = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        name, _, pct = part.partition("=")
        name = name.strip().lower()
        try:
            level = int(pct) if pct else 100
        except ValueError:
            raise NoiseError(f"niveau invalide dans {part!r} (ex. pluie=40)") from None
        if not 0 <= level <= 100:
            raise NoiseError(f"{name} : niveau de 0 à 100")
        if name not in COLORS and name not in sounds:
            known = ", ".join(list(COLORS) + list(sounds)) or "aucun"
            raise NoiseError(f"son inconnu : {name!r} (disponibles : {known} ; fichiers dans {sounds_dir()})")
        if level:
            mix.append((name, level))
    if not mix:
        raise NoiseError("mixage vide")
    return mix


def _source(name: str, seconds: int, sounds: dict[str, Path]) -> str:
    fmt = f"-t wav -r {RATE} -c {CHANNELS} -b 16"
    if name in COLORS:
        return f"sox -q -n {fmt} - synth {seconds} {name}noise"
    # fichier répété en boucle, coupé ensuite par trim
    return f"sox -q {shlex.quote(str(sounds[name]))} {fmt} - repeat {seconds} trim 0 {seconds}"


def build_pipeline(mix: list[tuple[str, int]], seconds: int, mac: str,
                   sounds: dict[str, Path] | None = None) -> str:
    """Commande shell : sources sox (mixées si plusieurs) | aplay vers BlueALSA."""
    sounds = sounds or {}
    if seconds <= 0:
        raise NoiseError("durée nulle")
    fmt = f"-t wav -r {RATE} -c {CHANNELS} -b 16"
    if len(mix) == 1:
        name, level = mix[0]
        producer = f"{_source(name, seconds, sounds)} vol {level / 100:g}"
    else:
        # avec -v explicite, sox -m additionne sans réduire : on divise par le nombre
        # d'entrées pour ne pas saturer, en gardant les proportions du mixage
        n = len(mix)
        inputs = " ".join(f"-v {level / 100 / n:.3g} {shlex.quote('|' + _source(name, seconds, sounds))}"
                          for name, level in mix)
        producer = f"sox -q -m {inputs} {fmt} - trim 0 {seconds}"
    device = shlex.quote(f"bluealsa:DEV={mac},PROFILE=a2dp")
    return f"{producer} | aplay -q -D {device} -"


def a2dp_connect(mac: str, timeout: float = 20) -> None:
    """Connecte le profil audio (le réveil doit être appairé : `wakey noise pair`)."""
    out = _run(["bluetoothctl", "info", mac])
    if "Paired: yes" not in out:
        # aucune clé n'est mémorisée (Bonded: no) : l'appairage « sans code » est refait
        # à chaque fois que BlueZ l'a oublié, par exemple après un redémarrage du Pi
        pair(mac)
        if "Paired: yes" not in _run(["bluetoothctl", "info", mac]):
            raise NoiseError("appairage impossible (téléphone connecté au réveil ?)")
    if "Connected: yes" in out and _bluealsa_ready(mac):
        return
    _run(["bluetoothctl", "connect", mac], timeout=timeout)
    for _ in range(10):
        if _bluealsa_ready(mac):
            return
        time.sleep(0.5)
    raise NoiseError("connexion audio impossible (téléphone connecté au réveil ?)")


def _bluealsa_ready(mac: str) -> bool:
    return f"DEV={mac}" in _run(["bluealsa-aplay", "-L"])


def _run(cmd: list[str], timeout: float = 15) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except FileNotFoundError:
        raise NoiseError(f"{cmd[0]} introuvable : sudo apt install bluez bluez-alsa-utils sox") from None
    except subprocess.TimeoutExpired:
        return ""


def pcm_path(mac: str) -> str:
    return f"/org/bluealsa/hci0/dev_{mac.replace(':', '_')}/a2dpsrc/sink"


def set_stream_volume(mac: str, percent: int) -> None:
    """Volume du flux (0-100 %), appliqué par BlueALSA avant l'envoi (« soft volume »).
    Le volume du réveil (03 84) ne règle que la radio : vérifié à l'oreille le 2026-12-06."""
    if not 0 <= percent <= 100:
        raise NoiseError("volume du bruit : 0 à 100 %")
    level = str(round(percent * 127 / 100))
    out = subprocess.run(["bluealsa-cli", "volume", pcm_path(mac), level, level],
                         capture_output=True, text=True, timeout=10)
    if out.returncode:
        raise NoiseError(f"réglage du volume impossible : {out.stderr.strip() or 'bluealsa-cli'}")


def pair(mac: str) -> str:
    """Appairage sans code (le réveil n'a pas besoin d'être en mode appairage si une
    connexion de commande vient d'avoir lieu : BlueZ connaît alors l'appareil)."""
    out = _run(["bluetoothctl", "--agent", "NoInputNoOutput", "pair", mac], timeout=40)
    _run(["bluetoothctl", "trust", mac])
    return out


def start(pipeline: str) -> int:
    """Lance le flux détaché (nouveau groupe de processus) et mémorise son pgid."""
    stop_stream()
    proc = subprocess.Popen(["sh", "-c", pipeline], start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    path = state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(proc.pid))
    return proc.pid


def running() -> int | None:
    try:
        pgid = int(state_file().read_text())
        os.killpg(pgid, 0)
        return pgid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def stop_stream() -> bool:
    pgid = running()
    state_file().unlink(missing_ok=True)
    if pgid is None:
        return False
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    return True
