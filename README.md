# wakey

Pilote le réveil **Soundcore Wakey (A3300)** depuis Linux, en Bluetooth, sans
l'appli mobile. Le protocole a été déduit de captures réelles et d'essais : voir
[docs/protocol.md](docs/protocol.md).

Testé sur un Raspberry Pi 4 (Debian 13, BlueZ 5.82, Python 3.13) avec le Bluetooth
intégré.

## Prérequis

- Linux avec BlueZ et un contrôleur Bluetooth classique (BR/EDR) allumé :
  `bluetoothctl show` doit afficher `Powered: yes`. S'il est bloqué :
  `sudo rfkill unblock bluetooth`.
- Python ≥ 3.11.
- Pour `wakey noise` seulement : `sudo apt install bluez-alsa-utils sox libsox-fmt-all`.
- **Pas d'appairage nécessaire** : le réveil accepte la connexion RFCOMM directement.
- Le réveil n'accepte **qu'une seule connexion de contrôle** à la fois : ferme l'appli
  Soundcore, ou coupe le Bluetooth du téléphone, avant d'utiliser `wakey`.

## Installation

```bash
cd ~/wakey
python3 -m venv .venv
.venv/bin/pip install -e .
ln -sf ~/wakey/.venv/bin/wakey ~/.local/bin/wakey   # optionnel, si ~/.local/bin est dans le PATH
```

Trouver l'adresse du réveil, puis l'enregistrer :

```bash
bluetoothctl --timeout 15 scan on      # chercher « Soundcore Wakey »
wakey config AA:BB:CC:DD:EE:FF         # écrit ~/.config/wakey/config.toml
```

## Usage

```bash
wakey info                       # firmware, luminosité, volume, radio, stations, minuteur, alarmes
wakey sync-time                  # met le réveil à l'heure de la machine
wakey brightness 3               # luminosité 1–5 (--no-save : sans enregistrer)
wakey volume 14                  # 0–31
wakey radio on 87.8              # station mémorisée (--any : autre fréquence) ; sans argument : station courante
wakey radio off
wakey stations list
wakey stations add 99.0          # aussi : stations remove 99.0 ; stations set 101.5 87.8 …
wakey timer start 30             # mode sommeil : minuteur à l'écran, radio coupée
wakey timer stop                 # aussi : timer set 15 ; timer status
wakey noise pair                 # une fois : appairage, nécessaire pour envoyer du son
wakey noise play --mix pink=30 --minutes 30 --volume 40  # bruit envoyé en Bluetooth (A2DP), volume en %
wakey noise volume 25             # pendant la lecture
wakey noise stop
wakey alarms list
wakey alarms add --time 06:45 --days semaine --name Boulot --radio 101.5
wakey alarms add --time 07:00 --tone xylophone --snooze 5 --snooze-count 3
wakey alarms set Boulot --time 06:50 --tone 1   # seules les options données changent
wakey alarms enable 2            # par numéro (alarms list) ou par nom
wakey alarms disable Vendredi
wakey alarms delete Boulot       # demande confirmation (-y pour l'éviter)
wakey alarms preview 6           # règle le volume de TOUTES les alarmes à 6, avec aperçu sonore
wakey raw 08ee00000001830a0000   # trame brute (debug)
```

Options globales, à placer **avant** la commande :
- `--mac` : adresse du réveil, à la place de celle de la config ;
- `--verbose` / `-v` : affiche les trames échangées ;
- `--dry-run` : affiche les trames sans rien envoyer.

Exemple : `wakey -v brightness 2`.

### Statut des commandes

| Commande | Statut |
|---|---|
| `info`, `alarms list` | ✅ lecture de l'état, vérifiée sur le réveil |
| `brightness` | ✅ vérifiée sur le réveil |
| `sync-time` | ✅ acquittée par le réveil, qui affiche ensuite l'heure du Pi |
| `alarms enable/disable` | ✅ vérifiée (état relu + appli Soundcore) |
| `volume` | ✅ vérifiée sur la radio (0 = muet) ; réglage conservé, comme aux boutons. Sans effet sur le bruit Bluetooth (voir `noise volume`) |
| `radio on/off` | ✅ vérifiée sur 101,5 et 87,8 MHz ; fréquences hors stations mémorisées avec `--any`, non testées |
| `alarms add` / `set` / `delete` | ✅ créées, modifiées et supprimées sur le réveil (relu ensuite) ; tonalité et snooze vérifiés dans l'appli |
| `alarms preview` | ✅ entendue |
| `stations` | ✅ `03 83` remplace toute la liste ; vérifiée en restaurant les 6 stations |
| `timer` | ✅ minuteur affiché, décompte, arrêt seul à la fin ; la radio est coupée au lancement |
| `noise` | ✅ bruit synthétisé ou mixé sur le Pi, envoyé en A2DP (BlueALSA + sox) : voir [docs/streaming.md](docs/streaming.md) |
| volume propre à une alarme | ❓ introuvable : l'alarme sonne au volume du réveil |

## Mise à l'heure automatique (systemd)

Un timer *utilisateur* lance `wakey sync-time` chaque nuit vers 03:30, juste après
les changements d'heure. Si le Pi était éteint, le passage est rattrapé au
démarrage. L'heure n'est envoyée que si l'horloge du Pi est synchronisée (NTP).
Si le réveil est occupé, le service fait jusqu'à 5 essais, espacés de 2 minutes.

```bash
loginctl enable-linger $USER          # timers actifs même sans session ouverte
mkdir -p ~/.config/systemd/user
ln -sf ~/wakey/systemd/wakey-sync-time.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now wakey-sync-time.timer
systemctl --user list-timers          # prochain passage
systemctl --user status wakey-sync-time.service   # résultat du dernier passage
```

## Home Assistant

Voir [docs/home-assistant.md](docs/home-assistant.md) : Home Assistant lance `wakey`
sur le Pi en SSH, à l'aide de `shell_command`.

## Développement

```bash
python3 -m unittest discover -s tests     # ou : pytest
python3 tools/parse_btsnoop.py captures/session-A.btsnoop --mac AA:BB:CC:DD:EE:FF --channel 2 --decode
```

- `tools/parse_btsnoop.py` : extrait le trafic RFCOMM ou GATT d'un journal HCI Android.
- `tools/replay.py` : rejoue des trames capturées.
- `captures/` : procédure de capture et scénarios. **Ne publie pas les fichiers
  `.btsnoop`** : ils contiennent la clé d'appairage du téléphone.

## Remerciements

Ce projet s'appuie sur le travail d'**[OpenSCQ30](https://github.com/Oppzippy/OpenSCQ30)**
(Oppzippy et contributeurs, GPL-3.0), application libre qui pilote les casques,
écouteurs et enceintes Soundcore. Sa liste d'UUID (`lib/src/devices/soundcore.rs`)
a permis d'identifier le canal de commande propriétaire du Wakey
(`0cf12d31-fac3-4553-bd80-d6832e7b3300`), et son format de trames a servi de point de
comparaison pour décoder celui du réveil (voir [docs/protocol.md](docs/protocol.md)). Aucun
code d'OpenSCQ30 n'est repris ici.

Projet indépendant, sans lien avec Anker ni Soundcore. « Soundcore » et « Wakey » sont
des marques de leurs propriétaires.

## Licence

[GNU GPL v3.0](LICENSE) ou toute version ultérieure.
