"""CLI `wakey` : pilotage du Soundcore Wakey (A3300) en Bluetooth RFCOMM."""

from __future__ import annotations

import datetime as dt
import sys
from contextlib import contextmanager
from typing import List, Optional

import typer

from . import config, noise
from .commands import (SOURCE_RADIO, SOURCE_TONE, TONES, Alarm, Wakey, WakeyError, find_alarm,
                       format_days, format_freq, frame_alarm_preview, parse_days, parse_freq,
                       parse_tone)
from .protocol import ProtocolError, parse_all
from .transport import DEFAULT_CHANNEL, RfcommTransport, TransportError

app = typer.Typer(help=__doc__, no_args_is_help=True, add_completion=False)
alarms_app = typer.Typer(help="Lister et modifier les alarmes.", no_args_is_help=True)
app.add_typer(alarms_app, name="alarms")
radio_app = typer.Typer(help="Allumer ou éteindre la radio FM.", no_args_is_help=True)
app.add_typer(radio_app, name="radio")
stations_app = typer.Typer(help="Stations radio mémorisées.", no_args_is_help=True)
app.add_typer(stations_app, name="stations")
timer_app = typer.Typer(help="Minuteur de sommeil (mode sommeil du réveil).", no_args_is_help=True)
app.add_typer(timer_app, name="timer")
noise_app = typer.Typer(help="Bruit blanc : son mixé sur le Pi, envoyé au réveil en Bluetooth (A2DP).",
                        no_args_is_help=True)
app.add_typer(noise_app, name="noise")

# Commandes observées dans les captures : `raw` refuse les autres sans --force.
KNOWN_COMMANDS = {"0181", "0182", "0183", "0184", "0185", "0186", "0283", "0284", "0285",
                  "0288", "0289", "0381", "0383", "0384", "0481", "0482", "0501"}


class Options:
    mac: str = ""
    channel: int = DEFAULT_CHANNEL
    verbose: bool = False
    dry_run: bool = False


opts = Options()


class DryTransport:
    """--dry-run : affiche les trames sans se connecter."""

    def request(self, frame: bytes, timeout=None):
        typer.echo(f"[dry-run] {parse_all(frame)[0]}   ({frame.hex()})")
        return [], []

    def listen(self, seconds):
        return []


def fail(msg: str, code: int = 1):
    typer.secho(f"erreur : {msg}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code)


@contextmanager
def connect():
    if opts.dry_run:
        yield Wakey(DryTransport())
        return
    if not opts.mac:
        fail("adresse du réveil inconnue : utiliser --mac ou `wakey config AA:BB:CC:DD:EE:FF`")
    log = (lambda m: typer.secho(f"  {m}", fg=typer.colors.BRIGHT_BLACK, err=True)) if opts.verbose else None
    try:
        with RfcommTransport(opts.mac, opts.channel, log=log) as t:
            yield Wakey(t)
    except (TransportError, ProtocolError, WakeyError) as e:
        fail(str(e))


@app.callback()
def main(
    mac: Optional[str] = typer.Option(None, "--mac", help="adresse Bluetooth du réveil"),
    channel: Optional[int] = typer.Option(None, "--channel", help="canal RFCOMM (2 par défaut)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="afficher les trames échangées"),
    dry_run: bool = typer.Option(False, "--dry-run", help="afficher les trames sans rien envoyer"),
):
    cfg = config.load()
    opts.mac = (mac or cfg.get("mac", "")).upper()
    opts.channel = channel or int(cfg.get("channel", DEFAULT_CHANNEL))
    opts.verbose = verbose
    opts.dry_run = dry_run


@app.command("config")
def config_cmd(mac: str = typer.Argument(..., help="adresse Bluetooth du réveil")):
    """Enregistrer l'adresse du réveil dans ~/.config/wakey/config.toml."""
    path = config.save_mac(mac, opts.channel)
    typer.echo(f"enregistré dans {path}")


@app.command()
def info():
    """Afficher l'état du réveil (firmware, luminosité, alarmes)."""
    with connect() as w:
        st = w.state()
    if opts.dry_run:
        return
    typer.echo(f"firmware   : {st.firmware}")
    typer.echo(f"série      : {st.serial}")
    typer.echo(f"luminosité : {st.brightness}")
    if st.volume is not None:
        typer.echo(f"volume     : {st.volume}")
        typer.echo(f"radio      : {format_freq(st.station)} ({'allumée' if st.radio_on else 'éteinte'})")
        typer.echo(f"stations   : {', '.join(format_freq(p) for p in st.presets)}")
    if st.timer_duration is not None:
        run = f", en cours : {_duration(st.timer_remaining)} restantes" if st.timer_running else ""
        typer.echo(f"minuteur   : {_duration(st.timer_duration)}{run}")
    typer.echo(f"alarmes    : {len(st.alarms)}")
    if opts.verbose:
        for rec in st.unknown:
            typer.echo(f"non décodé : {rec.hex(' ')}")


@app.command("sync-time")
def sync_time():
    """Mettre le réveil à l'heure locale de cette machine."""
    with connect() as w:
        now = w.sync_time(dt.datetime.now())
    typer.echo(f"heure envoyée : {now:%Y-%m-%d %H:%M:%S}")


@app.command()
def brightness(
    level: int = typer.Argument(..., min=1, max=5, help="1 (minimum) à 5 (maximum)"),
    no_save: bool = typer.Option(False, "--no-save", help="appliquer sans enregistrer (comme le curseur de l'appli)"),
):
    """Régler la luminosité de l'écran."""
    with connect() as w:
        w.set_brightness(level, save=not no_save)
    typer.echo(f"luminosité {level}{' (non enregistrée)' if no_save else ''}")


@app.command()
def volume(level: int = typer.Argument(..., min=0, max=31, help="0 à 31")):
    """Régler le volume (conservé, comme un réglage aux boutons)."""
    with connect() as w:
        w.set_volume(level)
    typer.echo(f"volume {level}")


@app.command()
def raw(
    frames: List[str] = typer.Argument(..., help="trame(s) en hexa, ex. 08ee00000001830a0000"),
    force: bool = typer.Option(False, "--force", help="autoriser une commande jamais capturée"),
    listen: float = typer.Option(0, "--listen", help="écouter N secondes après l'envoi"),
):
    """Envoyer des trames brutes et afficher les réponses (debug)."""
    data = []
    for hx in frames:
        try:
            frame = bytes.fromhex("".join(hx.split()))
            parsed = parse_all(frame)
        except (ValueError, ProtocolError) as e:
            fail(f"trame invalide {hx!r} : {e}", 2)
        if len(parsed) != 1 or not parsed[0].outbound:
            fail(f"{hx} : une seule trame sortante (08 ee 00 00 00 …) par argument", 2)
        if parsed[0].cmd_hex not in KNOWN_COMMANDS and not force:
            fail(f"commande {parsed[0].cmd_hex} jamais capturée : --force pour l'envoyer quand même", 2)
        data.append(frame)
    with connect() as w:
        for frame in data:
            response, others = w.t.request(frame)
            for f in others + response:
                typer.echo(str(f))
        for f in w.t.listen(listen) if listen else []:
            typer.echo(f"notif {f}")


# --------------------------------------------------------------------------
# Radio
# --------------------------------------------------------------------------
@radio_app.command("on")
def radio_on(
    freq: Optional[str] = typer.Argument(None, help="fréquence en MHz (ex. 101.5) ; défaut : station courante"),
    any_freq: bool = typer.Option(False, "--any", help="autoriser une fréquence hors des stations mémorisées"),
):
    """Allumer la radio (sur une station mémorisée, ou la station courante)."""
    try:
        wanted = parse_freq(freq) if freq else None
    except WakeyError as e:
        fail(str(e), 2)
    with connect() as w:
        if opts.dry_run:
            station = wanted or bytes.fromhex("a627")
        else:
            st = w.state()
            station = wanted or st.station
            if not station:
                fail("station courante inconnue : préciser une fréquence")
            if wanted and wanted not in st.presets and not any_freq:
                fail(f"{format_freq(wanted)} n'est pas une station mémorisée "
                     f"({', '.join(format_freq(p) for p in st.presets)}) : --any pour l'utiliser quand même", 2)
        w.radio(station)
    typer.echo(f"radio allumée : {format_freq(station)}")


@radio_app.command("off")
def radio_off():
    """Éteindre la radio."""
    with connect() as w:
        w.radio(None)
    typer.echo("radio éteinte")


# --------------------------------------------------------------------------
# Stations mémorisées
# --------------------------------------------------------------------------
def _freqs(values: List[str]) -> list[bytes]:
    try:
        return [parse_freq(v) for v in values]
    except WakeyError as e:
        fail(str(e), 2)


def _write_presets(w: Wakey, old: list[bytes], new: list[bytes], yes: bool):
    typer.echo(f"avant : {', '.join(format_freq(p) for p in old) or '(aucune)'}")
    typer.echo(f"après : {', '.join(format_freq(p) for p in new)}")
    if not yes and not opts.dry_run and not typer.confirm("remplacer la liste des stations ?"):
        raise typer.Exit(1)
    w.set_presets(new)
    if not opts.dry_run and w.state().presets != new:
        fail("le réveil n'a pas enregistré la nouvelle liste")


@stations_app.command("list")
def stations_list():
    """Afficher les stations mémorisées."""
    with connect() as w:
        st = w.state()
    for i, p in enumerate(st.presets, 1):
        typer.echo(f"{i}. {format_freq(p)}")


@stations_app.command("set")
def stations_set(
    freqs: List[str] = typer.Argument(..., help="fréquences en MHz, dans l'ordre (ex. 101.5 87.8)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="ne pas demander confirmation"),
):
    """Remplacer TOUTE la liste des stations mémorisées."""
    new = _freqs(freqs)
    with connect() as w:
        old = [] if opts.dry_run else w.state().presets
        _write_presets(w, old, new, yes)


@stations_app.command("add")
def stations_add(
    freq: str = typer.Argument(..., help="fréquence en MHz"),
    yes: bool = typer.Option(False, "--yes", "-y", help="ne pas demander confirmation"),
):
    """Ajouter une station à la fin de la liste."""
    new_one = _freqs([freq])[0]
    with connect() as w:
        old = [] if opts.dry_run else w.state().presets
        if new_one in old:
            fail(f"{format_freq(new_one)} est déjà mémorisée")
        _write_presets(w, old, old + [new_one], yes)


@stations_app.command("remove")
def stations_remove(
    freq: str = typer.Argument(..., help="fréquence en MHz"),
    yes: bool = typer.Option(False, "--yes", "-y", help="ne pas demander confirmation"),
):
    """Retirer une station de la liste."""
    gone = _freqs([freq])[0]
    with connect() as w:
        old = [gone] if opts.dry_run else w.state().presets
        if gone not in old:
            fail(f"{format_freq(gone)} n'est pas mémorisée")
        new = [p for p in old if p != gone]
        if not new:
            fail("impossible de retirer la dernière station")
        _write_presets(w, old, new, yes)


# --------------------------------------------------------------------------
# Minuteur de sommeil
# --------------------------------------------------------------------------
def _duration(seconds: int) -> str:
    m, s = divmod(seconds, 60)
    return f"{m} min" + (f" {s:02d} s" if s else "")


@timer_app.command("start")
def timer_start(minutes: Optional[int] = typer.Argument(None, min=1, max=1092,
                                                         help="durée ; défaut : durée enregistrée")):
    """Lancer le mode sommeil : minuteur à l'écran, radio coupée, arrêt à la fin."""
    with connect() as w:
        if minutes:
            w.set_sleep_duration(minutes * 60)
        w.sleep(True)
        st = None if opts.dry_run else w.state()
    if st:
        typer.echo(f"minuteur lancé : {_duration(st.timer_duration or 0)}")


@timer_app.command("stop")
def timer_stop():
    """Arrêter le mode sommeil."""
    with connect() as w:
        w.sleep(False)
    typer.echo("minuteur arrêté")


@timer_app.command("set")
def timer_set(minutes: int = typer.Argument(..., min=1, max=1092, help="durée en minutes")):
    """Enregistrer la durée du minuteur sans le lancer."""
    with connect() as w:
        w.set_sleep_duration(minutes * 60)
    typer.echo(f"durée du minuteur : {minutes} min")


@timer_app.command("status")
def timer_status():
    """Afficher la durée et le temps restant."""
    with connect() as w:
        st = w.state()
    if st.timer_duration is None:
        return
    typer.echo(f"durée : {_duration(st.timer_duration)}")
    typer.echo(f"en cours : {_duration(st.timer_remaining)} restantes" if st.timer_running else "arrêté")


# --------------------------------------------------------------------------
# Bruit blanc (A2DP)
# --------------------------------------------------------------------------
@noise_app.command("pair")
def noise_pair():
    """Appairer le Pi au réveil (une fois ; nécessaire pour envoyer du son)."""
    with connect() as w:  # une connexion de commande fait connaître le réveil à BlueZ
        w.state()
    if opts.dry_run:
        return
    try:
        out = noise.pair(opts.mac)
    except noise.NoiseError as e:
        fail(str(e))
    typer.echo("appairé" if "successful" in out or "AlreadyExists" in out else out.strip() or "échec")


@noise_app.command("sounds")
def noise_sounds():
    """Lister les sons disponibles pour --mix."""
    typer.echo("synthétisés : " + ", ".join(noise.COLORS))
    files = noise.available_sounds()
    typer.echo(f"fichiers ({noise.sounds_dir()}) : " + (", ".join(files) or "aucun"))


@noise_app.command("play")
def noise_play(
    mix: str = typer.Option("pink=30", "--mix", help="sons et niveaux 0-100, ex. pluie=40,oiseaux=25,pink=10"),
    minutes: Optional[int] = typer.Option(None, "--minutes", min=1, max=1092,
                                          help="durée ; défaut : durée du minuteur du réveil"),
    level: Optional[int] = typer.Option(None, "--volume", min=0, max=100,
                                        help="volume du bruit 0-100 % (le volume du réveil ne s'applique pas au Bluetooth)"),
):
    """Jouer du bruit sur le réveil, avec le minuteur affiché ; s'arrête seul à la fin."""
    try:
        parsed = noise.parse_mix(mix, noise.available_sounds())
    except noise.NoiseError as e:
        fail(str(e), 2)
    with connect() as w:
        seconds = minutes * 60 if minutes else (300 if opts.dry_run else (w.state().timer_duration or 1800))
        pipeline = noise.build_pipeline(parsed, seconds, opts.mac, noise.available_sounds())
        if opts.dry_run:
            typer.echo(f"[dry-run] {pipeline}")
        else:
            try:
                noise.a2dp_connect(opts.mac)
                if level is not None:
                    noise.set_stream_volume(opts.mac, level)
            except noise.NoiseError as e:
                fail(str(e))
        if minutes:
            w.set_sleep_duration(seconds)
        w.sleep(True)  # minuteur à l'écran ; le réveil ne coupe pas le son lui-même
        if not opts.dry_run:
            noise.start(pipeline)
    typer.echo(f"bruit lancé pour {seconds // 60} min : "
               + ", ".join(f"{n} {lv} %" for n, lv in parsed))


@noise_app.command("stop")
def noise_stop():
    """Arrêter le bruit et le minuteur."""
    stopped = False if opts.dry_run else noise.stop_stream()
    with connect() as w:
        w.sleep(False)
    typer.echo("bruit arrêté" if stopped else "aucun bruit en cours ; minuteur arrêté")


@noise_app.command("volume")
def noise_volume(level: int = typer.Argument(..., min=0, max=100, help="0-100 %")):
    """Régler le volume du bruit, même pendant la lecture."""
    if opts.dry_run:
        typer.echo(f"[dry-run] bluealsa-cli volume {noise.pcm_path(opts.mac)} {round(level * 1.27)}")
        return
    try:
        noise.set_stream_volume(opts.mac, level)
    except noise.NoiseError as e:
        fail(str(e))
    typer.echo(f"volume du bruit : {level} %")


@noise_app.command("status")
def noise_status():
    """Indiquer si un bruit est en cours."""
    typer.echo("bruit en cours" if noise.running() else "aucun bruit en cours")


# --------------------------------------------------------------------------
# Alarmes
# --------------------------------------------------------------------------
@alarms_app.command("list")
def alarms_list():
    """Lister les alarmes (le numéro sert aux autres commandes)."""
    with connect() as w:
        alarms = w.alarms()
    for i, a in enumerate(alarms, 1):
        state = "activée   " if a.enabled else "désactivée"
        typer.echo(f"{i}. {a.time}  {state}  {format_days(a.days):<20} "
                   f"{a.name or '(sans nom)':<15} {a.sound_label:<28} {a.snooze_label}")
    if not alarms and not opts.dry_run:
        typer.echo("aucune alarme")


def _toggle(ref: str, enabled: bool):
    with connect() as w:
        try:
            alarm = find_alarm(w.alarms(), ref) if not opts.dry_run else None
        except WakeyError as e:
            fail(str(e))
        if alarm is None:
            typer.echo("[dry-run] l'alarme est choisie après lecture de l'état")
            return
        w.set_alarm_enabled(alarm, enabled)
    typer.echo(f"{alarm.time} {alarm.name or '(sans nom)'} : {'activée' if enabled else 'désactivée'}")


@alarms_app.command("enable")
def alarms_enable(ref: str = typer.Argument(..., help="numéro (alarms list) ou nom")):
    """Activer une alarme."""
    _toggle(ref, True)


@alarms_app.command("disable")
def alarms_disable(ref: str = typer.Argument(..., help="numéro (alarms list) ou nom")):
    """Désactiver une alarme."""
    _toggle(ref, False)


def _apply(alarm: Alarm, time, days, name, enable, radio, tone, snooze, snooze_count, presets):
    """Applique les options communes à `alarms add` et `alarms set`."""
    try:
        if time:
            hh, mm = (int(x) for x in time.split(":"))
            if not (0 <= hh < 24 and 0 <= mm < 60):
                raise ValueError
            alarm.hour, alarm.minute = hh, mm
        if days is not None:
            alarm.days = parse_days(days)
        if name is not None:
            name.encode("ascii")
            if len(name) > 20:
                fail("--name : 20 caractères au plus", 2)
            alarm.name = name
        if enable is not None:
            alarm.enabled = enable
        if radio and tone:
            fail("--radio ou --tone, pas les deux", 2)
        if radio:
            freq = parse_freq(radio)
            if presets is not None and freq not in presets:
                fail(f"{format_freq(freq)} n'est pas une station mémorisée", 2)
            alarm.source, alarm.ringtone = SOURCE_RADIO, freq
        elif tone:
            count = alarm.snooze_count if alarm.is_tone else 3
            alarm.source, alarm.ringtone = SOURCE_TONE, bytes([parse_tone(tone), count])
        if snooze is not None:
            if not 0 <= snooze <= 30:
                fail("--snooze : 0 à 30 minutes", 2)
            alarm.snooze_minutes = snooze
        if snooze_count is not None:
            if not alarm.is_tone:
                fail("--snooze-count : seulement pour une alarme à tonalité", 2)
            if not 1 <= snooze_count <= 99:
                fail("--snooze-count : 1 à 99", 2)
            alarm.ringtone = bytes([alarm.tone, snooze_count])
    except WakeyError as e:
        fail(str(e), 2)
    except (ValueError, UnicodeEncodeError):
        fail("--time attend HH:MM et --name doit être en ASCII", 2)


def _show(alarm: Alarm, verb: str):
    typer.echo(f"{verb} : {alarm.time} {format_days(alarm.days)} {alarm.name or '(sans nom)'}, "
               f"{alarm.sound_label}, {alarm.snooze_label}, "
               f"{'activée' if alarm.enabled else 'désactivée'}")


TIME_OPT = typer.Option(None, "--time", help="HH:MM")
DAYS_OPT = typer.Option(None, "--days", help="lun,mar,… | semaine | weekend | tous | une-fois")
NAME_OPT = typer.Option(None, "--name", help="nom ASCII (20 caractères au plus)")
RADIO_OPT = typer.Option(None, "--radio", help="sonner sur cette station mémorisée (MHz)")
TONE_OPT = typer.Option(None, "--tone", help="sonner avec une tonalité : 1-10 ou nom (" + ", ".join(TONES) + ")")
SNOOZE_OPT = typer.Option(None, "--snooze", help="minutes de snooze (0 = aucun)")
COUNT_OPT = typer.Option(None, "--snooze-count", help="nombre de snooze (tonalité seulement)")


@alarms_app.command("add")
def alarms_add(
    time: str = typer.Option(..., "--time", help="HH:MM"),
    days: str = typer.Option("une-fois", "--days", help="lun,mar,… | semaine | weekend | tous | une-fois"),
    name: str = typer.Option("", "--name", help="nom ASCII (20 caractères au plus)"),
    enable: bool = typer.Option(True, "--enable/--disable"),
    radio: Optional[str] = RADIO_OPT,
    tone: Optional[str] = TONE_OPT,
    snooze: int = typer.Option(0, "--snooze", help="minutes de snooze (0 = aucun)"),
    snooze_count: Optional[int] = COUNT_OPT,
):
    """Créer une alarme (par défaut : radio sur la station courante, une fois)."""
    with connect() as w:
        st = None if opts.dry_run else w.state()
        station = st.station if st and st.station else bytes.fromhex("a627")
        alarm = Alarm(created=0, modified=0, enabled=True, hour=0, minute=0, days=0,
                      ringtone=station, name="")
        _apply(alarm, time, days, name, enable, radio, tone, snooze, snooze_count,
               st.presets if st else None)
        w.create_alarm(alarm)
        if st and not any(a.created == alarm.created for a in w.alarms()):
            fail("le réveil n'a pas enregistré l'alarme")
    _show(alarm, "créée")


@alarms_app.command("set")
def alarms_set(
    ref: str = typer.Argument(..., help="numéro (alarms list) ou nom"),
    time: Optional[str] = TIME_OPT,
    days: Optional[str] = DAYS_OPT,
    name: Optional[str] = NAME_OPT,
    enable: Optional[bool] = typer.Option(None, "--enable/--disable"),
    radio: Optional[str] = RADIO_OPT,
    tone: Optional[str] = TONE_OPT,
    snooze: Optional[int] = SNOOZE_OPT,
    snooze_count: Optional[int] = COUNT_OPT,
):
    """Modifier une alarme existante (seules les options données changent)."""
    with connect() as w:
        if opts.dry_run:
            fail("--dry-run : l'alarme à modifier n'est connue qu'après lecture de l'état", 2)
        st = w.state()
        try:
            alarm = find_alarm(st.alarms, ref)
        except WakeyError as e:
            fail(str(e))
        _apply(alarm, time, days, name, enable, radio, tone, snooze, snooze_count, st.presets)
        w.edit_alarm(alarm)
    _show(alarm, "modifiée")


@alarms_app.command("delete")
def alarms_delete(
    ref: str = typer.Argument(..., help="numéro (alarms list) ou nom"),
    yes: bool = typer.Option(False, "--yes", "-y", help="ne pas demander confirmation"),
):
    """Supprimer une alarme (définitif)."""
    with connect() as w:
        if opts.dry_run:
            fail("--dry-run : l'alarme à supprimer n'est connue qu'après lecture de l'état", 2)
        try:
            alarm = find_alarm(w.alarms(), ref)
        except WakeyError as e:
            fail(str(e))
        _show(alarm, "à supprimer")
        if not yes and not typer.confirm("supprimer définitivement cette alarme ?"):
            raise typer.Exit(1)
        w.delete_alarm(alarm)
        if any(a.created == alarm.created for a in w.alarms()):
            fail("l'alarme est toujours présente")
    typer.echo("supprimée")


@alarms_app.command("preview")
def alarms_preview(level: int = typer.Argument(6, min=0, max=31, help="volume 0-31")):
    """Règle le volume de TOUTES les alarmes et en fait entendre un aperçu."""
    with connect() as w:
        w.t.request(frame_alarm_preview(level))
        for _ in w.t.listen(20):
            pass
    typer.echo(f"volume des alarmes : {level}")


def run():
    try:
        app()
    except BrokenPipeError:
        sys.exit(0)


if __name__ == "__main__":
    run()
