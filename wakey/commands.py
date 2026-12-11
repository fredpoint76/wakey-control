"""Commandes de haut niveau du Wakey.

Trames observées dans les captures ou déduites par essais sur le réveil ;
voir docs/protocol.md pour le statut (confirmé / supposé) de chaque champ.
"""

from __future__ import annotations

import datetime as dt
import struct
import time
from dataclasses import dataclass, field

from .protocol import Frame, build

DAY_NAMES = ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")  # bit 0 = lundi

# Tonalités d'alarme, dans l'ordre de l'appli : octet 18 = index + 1 (01 et 0a vérifiés).
TONES = ("Mélodie au piano", "Horloge digitale", "Céleste", "Mélodie", "Entraînante",
         "Sonnette d'alarme", "Échos", "Halo", "Nature", "Xylophone")
SOURCE_RADIO, SOURCE_TONE = 0x00, 0x01

CMD_SET_TIME = "0181"
CMD_BRIGHTNESS = "0182"
CMD_STATE = "0183"
CMD_ALARM_PREVIEW = "0283"
CMD_ALARM_ENABLE = "0284"
CMD_ALARM_DELETE = "0285"
CMD_ALARM_EDIT = "0289"
CMD_RADIO = "0381"
CMD_PRESETS = "0383"
CMD_VOLUME = "0384"
CMD_SLEEP = "0481"
CMD_SLEEP_DURATION = "0482"

OP_CREATE, OP_MODIFY = 0x00, 0x01  # octet après l'id dans 02 89


class WakeyError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Structures
# --------------------------------------------------------------------------
@dataclass
class Alarm:
    created: int  # horodatage Unix de création = identifiant
    modified: int  # horodatage Unix de dernière modification
    enabled: bool
    hour: int
    minute: int
    days: int  # masque, bit 0 = lundi
    ringtone: bytes  # octets 18-19 : radio = fréquence FM (a6 27 = 101,50 MHz) ;
    #                  tonalité = n° de tonalité (1-10) puis nombre de snooze
    name: str
    source: int = SOURCE_RADIO  # octet 17
    snooze_minutes: int = 0  # octet 20 (0 = pas de snooze)
    extra: int = 0  # octet 21, rôle inconnu : conservé tel quel
    raw: bytes = b""  # enregistrement complet, pour le debug

    @property
    def time(self) -> str:
        return f"{self.hour:02d}:{self.minute:02d}"

    @property
    def days_label(self) -> str:
        return format_days(self.days)

    @property
    def station(self) -> str:
        return format_freq(self.ringtone)

    @property
    def is_tone(self) -> bool:
        return self.source == SOURCE_TONE

    @property
    def tone(self) -> int:
        """N° de tonalité 1-10 (alarme à tonalité seulement)."""
        return self.ringtone[0]

    @property
    def snooze_count(self) -> int:
        """Nombre de snooze (alarme à tonalité seulement)."""
        return self.ringtone[1] if self.is_tone else 0

    @property
    def sound_label(self) -> str:
        if self.is_tone:
            t = self.tone
            return f"tonalité {TONES[t - 1] if 1 <= t <= len(TONES) else f'n°{t}'}"
        return f"radio {self.station}"

    @property
    def snooze_label(self) -> str:
        if not self.snooze_minutes:
            return "pas de snooze"
        count = f" x{self.snooze_count}" if self.is_tone else ""
        return f"snooze {self.snooze_minutes} min{count}"

    @classmethod
    def parse(cls, rec: bytes) -> "Alarm":
        if len(rec) < 22 or rec[0] != 0x01:
            raise WakeyError(f"enregistrement d'alarme invalide : {rec.hex(' ')}")
        created, modified = struct.unpack_from("<I", rec, 3)[0], struct.unpack_from("<I", rec, 8)[0]
        return cls(
            created=created,
            modified=modified,
            enabled=bool(rec[12]),
            hour=rec[14],
            minute=rec[15],
            days=rec[16],
            ringtone=bytes(rec[18:20]),
            name=rec[22:].decode("ascii", "replace"),
            source=rec[17],
            snooze_minutes=rec[20],
            extra=rec[21],
            raw=bytes(rec),
        )


@dataclass
class DeviceState:
    firmware: str = ""
    serial: str = ""
    brightness: int | None = None
    volume: int | None = None  # volume actuel (suit aussi les boutons du réveil)
    alarm_volume: int | None = None  # volume commun à toutes les alarmes (02 83)
    radio_on: bool = False
    station: bytes = b""  # station radio courante (2 octets)
    presets: list[bytes] = field(default_factory=list)  # stations mémorisées
    timer_running: bool = False  # mode sommeil en cours (04 81)
    timer_duration: int | None = None  # durée du minuteur, en secondes (04 82)
    timer_remaining: int = 0  # secondes restantes
    alarms: list[Alarm] = field(default_factory=list)
    unknown: list[bytes] = field(default_factory=list)  # enregistrements non décodés

    @classmethod
    def parse(cls, frames: list[Frame]) -> "DeviceState":
        st = cls()
        for f in sorted(frames, key=lambda f: f.index):
            rec = f.body
            if not rec:
                continue
            if rec[0] == 0x00 and len(rec) >= 24:
                st.firmware = rec[1:6].decode("ascii", "replace")
                st.serial = rec[6:22].decode("ascii", "replace")
                st.brightness = rec[23]
                if len(rec) >= 30:
                    st.timer_running = bool(rec[25])
                    st.timer_duration = struct.unpack_from("<H", rec, 26)[0]
                    st.timer_remaining = struct.unpack_from("<H", rec, 28)[0]
                if len(rec) >= 35:
                    st.radio_on = bool(rec[30])
                    st.volume = rec[31]
                    st.station = bytes(rec[32:34])
                    count = rec[34]
                    st.presets = [bytes(rec[35 + 2 * i:37 + 2 * i]) for i in range(count)
                                  if 37 + 2 * i <= len(rec)]
                    if len(rec) > 35 + 2 * count:
                        st.alarm_volume = rec[35 + 2 * count]
                st.unknown.append(rec)
            elif rec[0] == 0x01:
                st.alarms.append(Alarm.parse(rec))
            else:
                st.unknown.append(rec)
        return st


def format_days(mask: int) -> str:
    if mask == 0:
        return "une fois"
    if mask == 0x7F:
        return "tous les jours"
    return ",".join(name for bit, name in enumerate(DAY_NAMES) if mask & (1 << bit))


def format_freq(raw: bytes) -> str:
    """Fréquence FM : 2 octets little-endian en pas de 10 kHz (a6 27 → « 101.50 MHz »)."""
    return f"{int.from_bytes(raw, 'little') / 100:.2f} MHz"


def parse_freq(text: str) -> bytes:
    """« 101.5 » / « 101,5 » (MHz) -> 2 octets little-endian en pas de 10 kHz."""
    try:
        mhz = float(text.replace(",", ".").lower().removesuffix("mhz").strip())
    except ValueError:
        raise WakeyError(f"fréquence invalide : {text!r} (ex. 101.5)") from None
    if not 87.5 <= mhz <= 108.0:
        raise WakeyError("fréquence FM : 87.5 à 108.0 MHz")
    return round(mhz * 100).to_bytes(2, "little")


def parse_tone(text: str) -> int:
    """« 10 » / « xylo » / « Mélodie au piano » -> n° de tonalité 1-10."""
    import unicodedata

    def norm(t: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if c.isalnum())

    text = text.strip()
    if text.isdigit():
        n = int(text)
        if 1 <= n <= len(TONES):
            return n
    else:
        wanted = norm(text)
        exact = [i for i, t in enumerate(TONES, 1) if norm(t) == wanted]
        prefix = [i for i, t in enumerate(TONES, 1) if norm(t).startswith(wanted)]
        if exact or len(prefix) == 1:
            return (exact or prefix)[0]
    raise WakeyError("tonalité : " + ", ".join(f"{i} {t}" for i, t in enumerate(TONES, 1)))


def parse_days(text: str) -> int:
    """'lun,mar' / 'semaine' / 'weekend' / 'tous' / 'une-fois' -> masque."""
    text = text.strip().lower()
    presets = {"tous": 0x7F, "tous-les-jours": 0x7F, "semaine": 0x1F, "weekend": 0x60,
               "week-end": 0x60, "une-fois": 0, "once": 0}
    if text in presets:
        return presets[text]
    mask = 0
    for part in text.split(","):
        part = part.strip()[:3]
        if part not in DAY_NAMES:
            raise WakeyError(f"jour inconnu : {part!r} (attendu : {', '.join(DAY_NAMES)})")
        mask |= 1 << DAY_NAMES.index(part)
    return mask


# --------------------------------------------------------------------------
# Construction des trames
# --------------------------------------------------------------------------
def frame_state() -> bytes:
    return build(CMD_STATE, b"\x00")


def frame_set_time(now: dt.datetime) -> bytes:
    # Dernier octet : 01 dans les deux captures, rôle inconnu -> reproduit tel quel.
    return build(CMD_SET_TIME, bytes([now.year - 2000, now.month, now.day,
                                      now.hour, now.minute, now.second, 0x01]))


def frame_brightness(level: int, save: bool = True) -> bytes:
    if not 1 <= level <= 5:
        raise WakeyError("luminosité : 1 à 5")
    return build(CMD_BRIGHTNESS, bytes([1 if save else 0, level, 0]))


def frame_volume(level: int) -> bytes:
    if not 0 <= level <= 31:
        raise WakeyError("volume : 0 à 31")
    return build(CMD_VOLUME, bytes([level]))


def frame_radio(station: bytes | None) -> bytes:
    """03 81 : `01 + station` allume la radio sur cette fréquence, `00` l'éteint."""
    if station is None:
        return build(CMD_RADIO, bytes([0]))
    if len(station) != 2:
        raise WakeyError("station : 2 octets")
    return build(CMD_RADIO, bytes([1]) + station)


def frame_alarm_enable(alarm: Alarm, enabled: bool) -> bytes:
    return build(CMD_ALARM_ENABLE, bytes([int(enabled)]) + struct.pack("<I", alarm.created))


def frame_alarm_edit(alarm: Alarm, modified: int, op: int = OP_MODIFY) -> bytes:
    """02 89 : `id | op | modifié | EN Y hh mm JOURS SRC R1 R2 SNOOZE X | nom`.
    op 00 = créer, 01 = modifier. Y (01 dans la capture) n'est pas stocké."""
    name = alarm.name.encode("ascii")
    if len(alarm.ringtone) != 2:
        raise WakeyError("ringtone : 2 octets")
    body = (struct.pack("<I", alarm.created) + bytes([op]) + struct.pack("<I", modified)
            + bytes([int(alarm.enabled), 0x01, alarm.hour, alarm.minute, alarm.days, alarm.source])
            + alarm.ringtone + bytes([alarm.snooze_minutes, alarm.extra]) + name)
    return build(CMD_ALARM_EDIT, body)


def frame_alarm_delete(alarm: Alarm) -> bytes:
    return build(CMD_ALARM_DELETE, struct.pack("<I", alarm.created))


def frame_alarm_preview(level: int) -> bytes:
    """02 83 : règle le volume commun à toutes les alarmes, avec pré-écoute sonore."""
    if not 0 <= level <= 31:
        raise WakeyError("volume : 0 à 31")
    return build(CMD_ALARM_PREVIEW, bytes([level]))


def frame_presets(stations: list[bytes]) -> bytes:
    """03 83 : REMPLACE toute la liste des stations mémorisées (2 octets chacune)."""
    if not stations:
        raise WakeyError("au moins une station")
    for s in stations:
        if len(s) != 2 or not 8750 <= int.from_bytes(s, "little") <= 10800:
            raise WakeyError(f"station invalide : {s.hex(' ')}")
    return build(CMD_PRESETS, b"".join(stations))


def frame_sleep(on: bool) -> bytes:
    """04 81 : `01 00` lance le mode sommeil (minuteur, radio coupée), `00 00` l'arrête."""
    return build(CMD_SLEEP, bytes([1 if on else 0, 0]))


def frame_sleep_duration(seconds: int) -> bytes:
    if not 1 <= seconds <= 0xFFFF:
        raise WakeyError("durée du minuteur : 1 s à 18 h")
    return build(CMD_SLEEP_DURATION, struct.pack("<H", seconds))


# --------------------------------------------------------------------------
# Client
# --------------------------------------------------------------------------
class Wakey:
    """Client de haut niveau ; `transport` doit fournir request(frame) -> (réponse, autres)."""

    def __init__(self, transport):
        self.t = transport

    def _request(self, frame: bytes) -> list[Frame]:
        response, _others = self.t.request(frame)
        return response

    def state(self) -> DeviceState:
        return DeviceState.parse(self._request(frame_state()))

    def alarms(self) -> list[Alarm]:
        return self.state().alarms

    def sync_time(self, now: dt.datetime | None = None) -> dt.datetime:
        now = now or dt.datetime.now()
        self._request(frame_set_time(now))
        return now

    def set_brightness(self, level: int, save: bool = True) -> None:
        self._request(frame_brightness(level, save))

    def set_volume(self, level: int) -> None:
        self._request(frame_volume(level))

    def set_alarm_volume(self, level: int) -> None:
        """Volume commun à toutes les alarmes. Le réveil joue un aperçu d'environ 5 s,
        pendant lequel il ne répond pas à `state()` : se déconnecter d'abord."""
        self._request(frame_alarm_preview(level))

    def radio(self, station: bytes | None) -> None:
        """Allume la radio sur `station` (2 octets), ou l'éteint si None."""
        self._request(frame_radio(station))

    def set_alarm_enabled(self, alarm: Alarm, enabled: bool) -> Alarm:
        resp = self._request(frame_alarm_enable(alarm, enabled))
        body = resp[0].body if resp else b""
        if len(body) >= 9 and body[0] == int(enabled):
            alarm.modified = struct.unpack_from("<I", body, 5)[0]
        alarm.enabled = enabled
        return alarm

    def edit_alarm(self, alarm: Alarm) -> Alarm:
        alarm.modified = int(time.time())
        self._request(frame_alarm_edit(alarm, alarm.modified))
        return alarm

    def create_alarm(self, alarm: Alarm) -> Alarm:
        """Crée l'alarme ; son id = horodatage de création (forcé à maintenant)."""
        alarm.created = alarm.modified = int(time.time())
        self._request(frame_alarm_edit(alarm, alarm.modified, op=OP_CREATE))
        return alarm

    def delete_alarm(self, alarm: Alarm) -> None:
        self._request(frame_alarm_delete(alarm))

    def set_presets(self, stations: list[bytes]) -> None:
        self._request(frame_presets(stations))

    def sleep(self, on: bool) -> None:
        self._request(frame_sleep(on))

    def set_sleep_duration(self, seconds: int) -> None:
        self._request(frame_sleep_duration(seconds))


def find_alarm(alarms: list[Alarm], ref: str) -> Alarm:
    """Retrouve une alarme par numéro (1…n, ordre de `alarms list`) ou par nom."""
    if ref.isdigit():
        i = int(ref)
        if 1 <= i <= len(alarms):
            return alarms[i - 1]
        raise WakeyError(f"pas d'alarme n°{i} ({len(alarms)} alarmes)")
    matches = [a for a in alarms if a.name.lower() == ref.lower()]
    if len(matches) == 1:
        return matches[0]
    raise WakeyError(f"alarme {ref!r} introuvable" if not matches else f"plusieurs alarmes nommées {ref!r}")
