# Protocole du Soundcore Wakey (A3300)

Légende : ✅ **confirmé** (source indiquée) · ❓ **supposé** (à vérifier sur capture).

## Identification

| Élément | Valeur | Statut |
|---|---|---|
| Adresse Bluetooth classique | `AA:BB:CC:DD:EE:FF` (publique), nom « Soundcore Wakey » | ✅ scan `bluetoothctl` du 2026-12-05 |
| Classe d'appareil | `0x240404` (audio, casque/enceinte) | ✅ `bluetoothctl info` |
| Adresse BLE | `D3:BB:CC:DD:EE:FF` (aléatoire) | ✅ scan LE |
| Lien BLE ↔ classique | Donnée constructeur BLE, clé `0xEEFF`, valeur `DD CC BB AA` : l'adresse classique à l'envers | ✅ `bluetoothctl info` |
| UUID de service BLE annoncé | `0109f5da-0000-1000-8000-00805f9b34fb` | ✅ annonce ; rôle inconnu |

## Services SDP (Bluetooth classique)

Source : `sdptool browse AA:BB:CC:DD:EE:FF` depuis le Pi 4, le 2026-12-05. ✅

| Service | Transport |
|---|---|
| A2DP Sink | L2CAP PSM 25 / AVDTP |
| AVRCP CT et TG | L2CAP PSM 23 / AVCTP |
| HandsFree | RFCOMM canal 1 |
| **Serial Port (propriétaire)** | **RFCOMM canal 2**, UUID `0cf12d31-fac3-4553-bd80-d6832e7b3300` |
| PnP Information | SDP |

## Transport de contrôle

- ✅ L'UUID du canal 2 appartient à la famille vendeur Soundcore. [OpenSCQ30](https://github.com/Oppzippy/OpenSCQ30)
  (`lib/src/devices/soundcore.rs`, commit 9c47abe) reconnaît le préfixe
  `0cf12d31-fac3-4553-bd80-d6832e7` ; les derniers chiffres donnent le modèle
  (`…3116` = A3116). Ici `…3300` = A3300.
- ✅ Le canal 2 est le canal de commande de l'appli : tout le trafic de l'appli
  Soundcore y passe (`captures/session-A.btsnoop`). Le canal 1 ne transporte que
  des commandes AT mains libres (HFP).

## Format des trames ✅

Source : `captures/session-A.btsnoop` (2026-12-05, 16:47–17:01). Les **96 trames** du
canal 2 respectent toutes ce format.

| Champ | Taille | Valeur |
|---|---|---|
| En-tête sortant (téléphone → réveil) | 5 o | `08 ee 00 00 00`, toujours |
| En-tête entrant (réveil → téléphone) | 5 o | `09 ff NN II 01` : `NN` = nombre de fragments (`00` = trame seule), `II` = index du fragment à partir de 0 |
| Commande | 2 o | groupe + code, ex. `01 81` |
| Longueur | 2 o, little-endian | longueur **totale** de la trame, en-tête compris |
| Corps | longueur − 9 | |
| Checksum | — | **aucun**. Différence avec les casques d'OpenSCQ30, qui ajoutent une somme sur 8 bits |

Chaque commande envoyée reçoit une réponse avec le **même code de commande**, souvent
sans corps : c'est un acquittement.

Exemple réel (mise à l'heure à 16:49:34) :
`08 ee 00 00 00 | 01 81 | 10 00 | 1a 0c 05 10 31 22 01`

## Commandes

✅ = valeurs vérifiées sans ambiguïté sur la capture. ❓ = interprétation à confirmer
avec les heures notées pendant la capture.

### Groupe 01 — appareil et réglages

| Cmd | Sens | Corps | Interprétation | Statut |
|---|---|---|---|---|
| `01 81` | → | `AA MM JJ hh mm ss XX` (1 octet chacun, année − 2000) | **Mise à l'heure**. `1a 0c 05 10 31 22` = 2026-12-05 16:49:34, l'heure exacte d'envoi. Rôle de `XX` (`01`) inconnu | ✅ (sauf `XX`) |
| `01 81` | ← | vide | acquittement | ✅ |
| `01 83` | → | `00` | demande l'état complet (à la connexion) | ✅ |
| `01 83` | → | `00` + paires (id création, id modification) des alarmes connues | demande l'état ; le réveil ne renvoie que les alarmes qui ont changé | ❓ très probable |
| `01 83` | ← | réponse en fragments, enregistrements typés (voir plus bas) | état complet | ✅ structure |
| `01 82` | → | `C N 00` | **luminosité** `N` = 1…5. ✅ Rejeu du 2026-12-05 : `C=00` change l'écran **immédiatement** (1 → minimum, 5 → maximum), et `C=01` applique puis **enregistre** la valeur, qu'on retrouve ensuite dans l'état. Que `C=00` ne soit pas enregistré reste une hypothèse : l'appli l'envoie pendant le glissement du curseur | ✅ ; ❓ non-enregistrement avec `C=00` |
| `01 85` | → | `00` / `01` | interrupteur, le réveil renvoie la valeur | ❓ réglage inconnu |
| `01 85` | ← | `01` | notification spontanée (capture C, 14:08:48 et 14:14:10), peut-être l'arrêt d'une alarme au bouton | ❓ |
| `01 86` | → | `E 01 00 07 00` | interrupteur `E` ; le réveil répond `00` | ❓ réglage inconnu |
| `01 84` | → | vide | envoyé à la fermeture de l'appli (captures A et C) | ✅ fin de session |

### Groupe 02 — alarmes

| Cmd | Sens | Corps | Interprétation | Statut |
|---|---|---|---|---|
| `02 84` | → | `E` + id création (4 o) | **activer (`01`) / désactiver (`00`) une alarme**. Tu as fait ces bascules pendant la capture (script B) : « Alarm » activée, « Vendredi » désactivée, week-end désactivée puis réactivée, « Alarm » désactivée | ✅ |
| `02 84` | ← | `E` + id création + **nouvel id modification** | | ✅ structure |
| `02 89` | → | id création (4) + `OP` + id modification (4) + `EN Y hh mm JOURS SRC T1 T2 SM X` + nom ASCII | **créer (`OP=00`) / modifier (`OP=01`) une alarme** (essais du 2026-12-05/06 ; `OP` 02, 03, ff : sans effet visible). Les octets après `EN` reprennent les offsets 13–21 de l'enregistrement d'alarme ; `Y` n'est pas stocké | ✅ |
| `02 85` | → | id création (4) | **supprimer une alarme** (essai du 2026-12-05, `Vol` supprimée puis absente de l'état) | ✅ |
| `02 83` | → | `VV` | **volume des alarmes** (commun à toutes), avec pré-écoute au volume `VV`. Capture D (2026-12-11) : dernier envoi `04` avant l'alarme de 15:40, `14` (20) avant celle de 15:43, différence entendue. Relu dans l'état, octet `35 + 2 × nb de stations`. Corps vide = pré-écoute forte. Pendant la pré-écoute (environ 5 s), le réveil ne répond pas à `01 83`. Coupée par la commande suivante ou la déconnexion | ✅ pour les alarmes radio |
| `02 86` | → | `SRC R1 R2` | pré-écoute du son d'une alarme (`00 a6 27` = radio 101,5) ; l'écho `03 81` suit | ❓ probable |
| `02 87` | → | vide | fin de la pré-écoute `02 86` (capture D : envoyé après chaque pré-écoute) | ❓ probable |
| `02 88` | ← | id création | notification après chaque modification d'alarme : id de la **prochaine alarme** (même valeur que la fin de l'enregistrement `00`) | ✅ probable |

### Groupe 03 — son

| Cmd | Sens | Corps | Interprétation | Statut |
|---|---|---|---|---|
| `03 81` | → | `01 SOURCE(2)` / `00` | ✅ **allume / éteint la radio** (rejeu du 2026-12-05 19:02 : `01 a6 27` allume la radio, `00` l'éteint ; observé). Le réveil répond en écho `01 a6 27` / `00 a6 27`. ✅ `SOURCE` est une **fréquence FM en pas de 10 kHz, little-endian** : `a6 27` = 0x27a6 = 10150 → 101,50 MHz ; `86 24` = 93,50 MHz. Même champ dans les alarmes : elles sonnent sur une station radio. Confirmé : la radio jouait 101,5 MHz | ✅ |
| `03 83` | → | `N × fréquence(2)` | **remplace la liste des stations mémorisées** ; le nombre se déduit de la longueur (corps de longueur impaire : ignoré). ⚠ `03 83 01 01` a remplacé les 6 stations par une seule, invalide (2026-12-06) ; restaurées avec `a6 27 4c 22 1e 23 36 29 0e 29 86 24` | ✅ |
| `03 84` | → | 1 octet `00`…`1f` | **volume** 0–31 (étapes A6–A7) : valeurs vues `10 11 13 00 1f 0e`, minimum et maximum inclus. Rejeu : agit immédiatement sur la radio en cours (`00` = muet) . L'octet `VV` de l'état donne le volume actuel (il suit aussi les boutons du réveil) | ✅ volume radio |

### Groupes 04 et 05

| Cmd | Sens | Corps | Interprétation |
|---|---|---|---|
| `04 81` | → | `01 00` / `00 00` | **Play / Stop du mode sommeil** (bouton Play de l'écran « bruit blanc » de l'appli, capture C) ; lance / arrête le **minuteur**. Écho `01` / `00`. ✅ L'état indique alors `T` = 01 et le temps restant | ✅ |
| `04 82` | → | durée u16 LE (s) | **durée du minuteur de sommeil** : `08 07` = 1800 s = 30 min (capture C, 14:26:35) ; `2c 01` = 5 min (valeur d'origine) | ✅ |
| `04 83` | → | ? | acquittée avec 1 ou 2 octets, aucun effet visible | ❓ |
| `04 01` | ← | `00 2c 01 00 00` | notification à l'allumage de la radio : mêmes octets que l'état 24–28 (minuteur) | ❓ |
| `05 01` | → / ← | vide / 26 octets | lecture d'un bloc d'infos (13 valeurs u16 ?), envoyée à chaque connexion de l'appli ; rôle inconnu ❓ |

**Bruit blanc** : l'appli propose un mixeur de 11 sons (pluie, oiseaux, vent, carillon,
camp en forêt, mer, gouttes d'eau, train, horloge, ferme, ventilateur), réglables de
0 à 100 %. Dans la capture C, régler ces niveaux **n'envoie aucune trame au réveil**
et aucun flux audio n'apparaît vers lui : seuls `04 81` (Play/Stop) et `04 82` (durée)
circulent.

Essais du 2026-12-06 depuis le Pi : `04 81 01 00` seul affiche le minuteur (30 min) à
l'écran **sans aucun son**, et éteint la radio en cours (`R` passe à 00). Avec une durée
de 60 s (`04 82 3c 00`), le minuteur s'arrête seul ensuite (`T` = 00). Conclusion
probable : **le bruit blanc est mixé et joué par le téléphone, puis envoyé au réveil
comme flux audio Bluetooth (A2DP)**. Les journaux HCI d'Android omettent par défaut les
paquets audio, ce qui explique leur absence. `04 81` ne fait que passer le réveil en
mode sommeil, avec écran et minuteur.

## Réponse d'état (`01 83`) : enregistrements

Le corps de chaque fragment commence par un octet de type.

### Type `00` — infos appareil
`00` + firmware ASCII `0.6.0` + numéro de série ASCII (16 caractères) + `01 NN` +
`00 T DDDD RRRR` + `R VV SSSS` + `NN` + `NN × station` + … (offsets dans l'enregistrement : `R` = 30, `VV` = 31, `SSSS` = 32–33, `NN` = 34)

- ✅ `T` (offset 25) = minuteur de sommeil en cours, `DDDD` (26–27) = sa durée en
  secondes (`04 82`), `RRRR` (28–29) = secondes restantes (300 → 289 en 11 s).
- `NN` = luminosité **validée** : ✅ elle valait `03`, puis `05` après « validation 5 »,
  puis `04` lors de la relecture depuis le Pi après « validation 4 ». Ça renforce
  l'hypothèse que `C=01` dans `01 82` sert à valider.
- `VV SSSS` : valait `05 86 24` au début de la capture, puis `0e a6 27` à la relecture.
  `0x0e` = 14 est le dernier volume envoyé (`03 84 0e`) et `a6 27` la dernière station
  écoutée (`03 81 01 a6 27`) : volume et station courants ✅
- ✅ `R` = radio allumée (`01`) / éteinte (`00`) : `01` après `wakey radio on 87.8`,
  `00` après `wakey radio off` (2026-12-05 19:16–19:20).
- ✅ `VV` = volume **actuel** : passé de `0e` (14) à `0a` (10) après un réglage aux
  boutons du réveil, l'écran affichant 10. ✅ `03 84` le modifie aussi, et durablement :
  `wakey volume 16` → `VV` = 16, toujours 16 (entendu et affiché) après extinction puis
  rallumage de la radio (2026-12-05 19:22–19:23).
- La suite de `VV SSSS` vaut `06 a6 27 4c 22 1e 23 36 29 0e 29 86 24 0a …`. Lue comme
  fréquences en pas de 10 kHz : `06` puis 101,50 / 87,80 / 89,90 / 105,50 / 105,10 /
  93,50 MHz : ✅ ce sont bien les **6 stations mémorisées** du réveil (confirmé par
  l'utilisateur le 2026-12-05). `06` = nombre de stations.

### Type `01` — alarme ✅ (structure), ❓ (sens de certains octets)

| Offset | Taille | Exemple « Vendredi » | Sens |
|---|---|---|---|
| 0 | 1 | `01` | type |
| 1 | 1 | `1e` | longueur de l'enregistrement (type compris) |
| 2 | 1 | `00` | ? |
| 3 | 4 | `61 1e c9 60` | **id = horodatage Unix de création**, little-endian |
| 7 | 1 | `00` | ? |
| 8 | 4 | `f8 e9 00 6b` | **horodatage Unix de dernière modification** ✅ (`af 33 14 6b` = 15:54:23 UTC, l'instant de la modification) |
| 12 | 1 | `01` | activée (`01`) / désactivée (`00`) ✅ ; une alarme « une fois » se désactive seule en sonnant |
| 13 | 1 | `00` | toujours `00` (l'octet `Y` de `02 89` n'est pas stocké) |
| 14 | 2 | `07 19` | **heure, minute** → 07:25 |
| 16 | 1 | `10` | **jours** : bit 0 = lundi … bit 6 = dimanche ❓ (« Semaine » = `0f` lun–jeu, « Vendredi » = `10`, sans nom = `60` sam–dim, `00` = une fois) |
| 17 | 1 | `00` | **source** : `00` = radio, `01` = tonalité ✅ |
| 18 | 2 | `a6 27` | radio : **station** (fréquence FM, pas de 10 kHz, LE) ✅. Tonalité : 18 = **n° de tonalité 1–10** dans l'ordre de l'appli (01 Mélodie au piano, 02 Horloge digitale, 03 Céleste, 04 Mélodie, 05 Entraînante, 06 Sonnette d'alarme, 07 Échos, 08 Halo, 09 Nature, 0a Xylophone ; 01 et 0a vérifiés) ; 19 = **nombre de snooze** (x3 vérifié) |
| 20 | 1 | `00` | **durée du snooze en minutes** ✅ (7 et 5 vérifiés ; sonnerie reprise 5 min après le bouton) |
| 21 | 1 | `00` | ? (pas le volume : identique pour deux alarmes réglées à des volumes différents, capture D) |
| 22 | … | `Vendredi` | nom ASCII, éventuellement vide |

Alarmes présentes dans la capture : « Semaine » 06:55 `0f`, sans nom 08:00 `60`,
« Vendredi » 07:25 `10`, « Alarm » 06:30, désactivée, puis modifiée.

### Type `03` — réglages
`03 2e 22 30 2a 05 01 00 01 00 07 00 00` ❓ (les octets `01 00 07 00` rappellent le
corps de `01 86`).

## Rejeu

| Date | Hôte | Trame | Résultat |
|---|---|---|---|
| 2026-12-05 | PC Windows (Python 3.12, socket Bluetooth natif) | `state` | ✅ réponse complète. Pas d'appairage nécessaire |
| 2026-12-05 | Pi 4 (`tools/replay.py state`) | `state` | ✅ même réponse. Pas d'appairage nécessaire |
| 2026-12-05 17:23–17:24 | Pi 4 | `brightness-1`, `brightness-5`, `brightness-commit-4` | ✅ écran au minimum, puis au maximum, puis retour à 4 (observé). Chaque trame est acquittée, et l'état relu indique 4 |
| 2026-12-05 17:33 | Pi 4 (`wakey sync-time`) | `01 81` avec `1a 0c 05 11 21 0f 01` | ✅ acquittée. Le réveil affiche ensuite la même heure que le Pi (observé ; il était sans doute déjà à l'heure) |
| 2026-12-05 | Pi 4 (`wakey alarms enable/disable Vendredi`) | `02 84` `01`/`00` + `61 1e c9 60` | ✅ acquittées ; l'état relu suit. Activation confirmée dans l'appli Soundcore. L'écran du réveil ne change pas (une autre alarme activée sonne avant) |
| 2026-12-05 19:02–19:03 | Pi 4 (`tools/voltest.py`, une connexion) | `03 81 01 a6 27`, `03 84` 13 / 00 / 0e, `03 81 00` | ✅ la radio s'allume (observé : ce n'est pas une sonnerie) ; volume plus fort, muet, puis normal (entendu). L'octet volume relu à la fin vaut 0e, la dernière valeur envoyée (non relu entre-temps). À l'allumage, notification spontanée `04 01` = `00 2c 01 00 00` (rôle inconnu ; `2c 01` figure aussi dans l'état) |
| 2026-12-05 19:16–19:20 | Pi 4 (`wakey radio on 87.8` / `radio off`) | `03 81 01 4c 22`, `03 81 00` | ✅ la radio joue sur 87,8 MHz (écran) ; échos `01 4c 22` / `00 4c 22`. État relu : `R` 01 puis 00, volume 10 après réglage aux boutons (écran : 10) |
| 2026-12-05 19:22–19:23 | Pi 4 (`wakey volume 16`, `radio off` / `on`) | `03 84 10` | ✅ volume relu 16 et entendu ; conservé après extinction / rallumage de la radio. Remis à 10 ensuite |

## Questions ouvertes

1. `01 85` et `01 86` : interrupteurs basculés entre la luminosité et le volume, hors script. Il faut une capture ciblée avec les heures.
2. Rôle de l'octet final `XX` de `01 81` (`01` les deux fois).
3. Volume des alarmes : global (`02 83`), aucun volume par alarme. À vérifier : une alarme à tonalité avait semblé sonner au volume du réveil (3), ce qui ne colle pas.
4. Bruit blanc depuis le Pi : il faudrait diffuser des fichiers audio vers le réveil en A2DP (appairage + PipeWire/BlueALSA), à tester.
5. Octet 21 de l'alarme, `04 83`, `03 88`, `05 01` : rôle inconnu.
6. `01 82` avec `C=00` : la valeur survit-elle à une reconnexion ? (lire l'état après `brightness-1` seul).
