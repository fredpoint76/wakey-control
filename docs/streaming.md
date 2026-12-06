# Envoyer du son au Wakey depuis le Pi (BlueALSA + sox)

## Constat

- Le réveil annonce un service **A2DP Sink** (SDP, PSM 25) : c'est aussi une enceinte
  Bluetooth.
- Le « bruit blanc » de l'appli est un mixeur de 11 sons réglés de 0 à 100 %. Aucun de
  ces réglages n'est envoyé sur le canal de commande. Depuis le Pi, `04 81 01 00`
  affiche le minuteur, mais aucun son ne sort. Le téléphone mixe donc lui-même les sons
  et les diffuse en A2DP. Le journal HCI d'Android n'enregistre pas le son, d'où son
  absence dans la capture.
- Le canal de commande n'a pas besoin d'appairage, mais l'A2DP, si.

## Solution proposée : BlueALSA + sox

| Brique | Rôle | Pourquoi |
|---|---|---|
| `bluez-alsa-utils` (paquet Debian) | expose le réveil comme périphérique ALSA `bluealsa` | service système léger, sans session ni serveur de son, adapté à un Pi sans écran |
| `sox` (+ `libsox-fmt-all`) | génère du bruit (blanc, rose, brun) et **mixe** plusieurs fichiers avec un niveau chacun | refait le mixeur de l'appli en une ligne |
| `wakey` (canal 2) | minuteur (`04 82`), mode sommeil (`04 81`) ; le volume `03 84` ne règle que la radio | l'écran du réveil affiche le minuteur, comme avec l'appli |

PipeWire + WirePlumber fonctionnerait aussi. C'est plus lourd sur un Pi sans écran : il
faut une session utilisateur (le *linger* est déjà actif) et un serveur de son. Je le
garderais pour le cas où le Pi doit aussi servir de récepteur audio pour d'autres
appareils.

### Mise en place (une fois)

```bash
sudo apt install bluez-alsa-utils sox libsox-fmt-all
bluetoothctl pair AA:BB:CC:DD:EE:FF      # appairage : nécessaire pour l'A2DP
bluetoothctl trust AA:BB:CC:DD:EE:FF
```

L'appairage ajoute le Pi à la liste des appareils connus du réveil. Le téléphone reste
appairé, mais un seul des deux peut être connecté à la fois.

### Lecture

```bash
bluetoothctl connect AA:BB:CC:DD:EE:FF
# bruit rose synthétique, 30 min :
sox -n -t wav -r 44100 -c 2 - synth 30:00 pinknoise vol 0.3 \
  | aplay -D bluealsa:DEV=AA:BB:CC:DD:EE:FF,PROFILE=a2dp -
# mixage de fichiers (sons enregistrés par toi ou libres de droits), un niveau par son :
sox -m -v 0.4 pluie.ogg -v 0.25 oiseaux.ogg -v 0.9 foret.ogg -t wav - repeat 99 trim 0 30:00 \
  | aplay -D bluealsa:DEV=AA:BB:CC:DD:EE:FF,PROFILE=a2dp -
```

### Intégration prévue dans `wakey`

```bash
wakey noise play --mix pluie=40,oiseaux=25,mer=40 --minutes 30
wakey noise play --color pink --minutes 15
wakey noise stop
```

1. `04 82` règle la durée, puis `04 81 01 00` passe en mode sommeil : minuteur à l'écran.
2. Connexion A2DP, puis `sox … | aplay` en tâche de fond, arrêtée à la fin du minuteur.
3. `noise stop` ou fin du minuteur : arrêt de la lecture, puis `04 81 00 00`.
4. Les sons se rangent dans `~/.local/share/wakey/sounds/<nom>.ogg` (fichiers fournis
   par toi : je ne télécharge rien). Le bruit blanc, rose ou brun est synthétisé par sox,
   sans aucun fichier.

## Résultats des essais (2026-12-06, Pi 4)

| Essai | Résultat |
|---|---|
| `apt install bluez-alsa-utils sox libsox-fmt-all` | ✅ service `bluealsa` actif (`-p a2dp-source -p a2dp-sink`) |
| Appairage | ✅ « sans code » (`NoInputNoOutput`) juste après une connexion de commande : le réveil n'était pas visible au scan. BlueZ indique `Bonded: no` : à revérifier après un redémarrage |
| Connexion A2DP | ✅ SBC, S16_LE stéréo 48 kHz |
| Bruit rose 20 s, hors mode sommeil | ✅ entendu (16:46) |
| Commande (canal 2) pendant le flux | ✅ `wakey volume`, `info`, `timer` fonctionnent |
| Mode sommeil 1 min + flux 2 min 30 | le son **continue** après la fin du minuteur (entendu jusqu'à 2 min 30) : le réveil ne coupe pas le flux, c'est au Pi de l'arrêter |
| Redémarrage du Pi (17:34) | aucune clé n'est enregistrée (`/var/lib/bluetooth/…/info` sans `[LinkKey]`, `Bonded: no`) : après redémarrage, `Paired: no`. Mais `wakey noise play` a quand même joué le son à 17:35 : le réveil accepte de nouveau l'appairage « sans code ». `noise play` refait désormais l'appairage tout seul si BlueZ l'a oublié |
| Redémarrage du réveil (débranché 10 s, 17:44) | alarmes, stations, volume et minuteur conservés ; le Pi est resté appairé et s'est reconnecté seul. `noise play` à 17:45 : son entendu, sans réappairage |
| `wakey noise play --mix pink=30,brown=30 --minutes 3`, puis `noise stop` après 1 min | ✅ flux lancé, minuteur affiché, tout arrêté par `noise stop` |

## Commandes `wakey noise`

```bash
wakey noise pair                                  # une fois
wakey noise sounds                                # sons disponibles
wakey noise play --mix pink=30 --minutes 30 --volume 40   # volume du flux, 0-100 %
wakey noise volume 25                                     # pendant la lecture
wakey noise play --mix pluie=40,oiseaux=25,brown=10
wakey noise stop
```

- Les fichiers se rangent dans `~/.local/share/wakey/sounds/` (`pluie.ogg` → `--mix pluie=40`).
  `white`, `pink`, `brown` sont synthétisés par sox.
- `play` règle le minuteur et l'affiche, lance le flux en arrière-plan pour exactement
  la durée demandée, puis rend la main. Le flux s'arrête seul à la fin.
- Avec plusieurs sons, chaque niveau est divisé par le nombre de sons pour éviter la
  saturation : monter `--volume` si c'est trop faible.
- **Volume** : le volume du réveil (`03 84`, `wakey volume`) ne s'applique **pas** au
  Bluetooth (vérifié : 4 → 9 → 0 → 9 sans changement). `--volume` / `noise volume`
  règlent le volume BlueALSA (0–127, en mode logiciel : le Pi atténue le flux), vérifié
  à l'oreille : 40 → 127 → 0 → 40.
- Un seul appareil à la fois : si le téléphone est connecté au réveil, la connexion
  audio du Pi échoue.

## Reste à vérifier

1. Le Bluetooth intégré du Pi 4 partage son antenne avec le Wi-Fi : vérifier que le son
   ne saute pas sur une longue durée.
