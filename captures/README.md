# Captures HCI Android du Wakey

Les fichiers `btsnoop_hci.log` contiennent la clé d'appairage téléphone ↔ réveil et
d'autres échanges Bluetooth du téléphone : **ne les publie pas**. Les rapports
`bugreport` complets contiennent encore plus de données personnelles : garde-en
seulement le fichier btsnoop, puis supprime le zip.

## 1. Préparer le téléphone (une seule fois)

1. **Options développeur** : Paramètres → À propos du téléphone → appuyer 7 fois sur
   « Numéro de build ».
2. Options développeur → **Journal de surveillance HCI Bluetooth** → **Activé**.
   Pas « Filtré » : ce mode tronque les données et rend les captures inutilisables.
3. **Couper puis rallumer le Bluetooth** pour démarrer l'enregistrement. Sur certains
   téléphones (Samsung, Xiaomi), il faut redémarrer le téléphone.
4. Installer `adb` sur le PC (Android SDK Platform-Tools), activer « Débogage USB »
   dans les options développeur et brancher le téléphone en USB. Vérifier avec :

   ```powershell
   adb devices
   ```

## 2. Pendant une session de capture

- Le **Pi doit être déconnecté** du réveil, sinon l'appli ne pourra pas se connecter.
- Ouvrir l'appli Soundcore et attendre que le Wakey soit connecté.
- **Une seule action à la fois**, et **au moins 10 secondes entre deux actions**.
- Noter l'**heure exacte du téléphone (avec les secondes)** pour chaque action dans
  `captures/session-X.md`. Le parseur affiche l'heure du téléphone, c'est elle qui sert
  à retrouver chaque action.
- Fermer l'appli à la fin de la session.

## 3. Récupérer le journal

```powershell
adb bugreport wakey-session-A.zip
```

Ça prend 1 à 3 minutes. Dans le zip, le fichier se trouve selon le téléphone à :
- `FS/data/misc/bluetooth/logs/btsnoop_hci.log` (Pixel et la plupart des Android) ;
- `FS/data/log/bt/btsnoop_hci.log` (Samsung).

Le copier dans ce dossier sous le nom `session-A.btsnoop`. En cas de doute, cherche
`btsnoop` dans l'archive.

Ensuite, sur le PC ou le Pi :

```bash
python3 tools/parse_btsnoop.py captures/session-A.btsnoop --mac AA:BB:CC:DD:EE:FF --channel 2 --decode
```

Si rien ne sort, essayer `--guess`, puis sans `--channel` ni `--mac` pour voir tout
le trafic.

## 4. Scénario proposé

Une valeur qui change d'un seul cran à chaque fois permet de repérer facilement
l'octet qui la porte.

### Session A — connexion, luminosité, volume
| # | Action dans l'appli | Heure |
|---|---|---|
| A1 | Ouvrir l'appli, attendre la connexion, ne rien toucher pendant 20 s | |
| A2 | Luminosité de l'écran : régler au minimum | |
| A3 | Luminosité : +1 cran | |
| A4 | Luminosité : +1 cran | |
| A5 | Luminosité : maximum | |
| A6 | Volume : régler sur une valeur, puis +1 | |
| A7 | Volume : +1 | |
| A8 | Fermer l'appli | |

### Session B — alarmes
Commencer avec **une seule alarme** dans l'appli si possible.

| # | Action | Heure |
|---|---|---|
| B1 | Ouvrir la liste des alarmes (sans rien modifier) | |
| B2 | Créer une alarme à **07:00**, tous les jours, sonnerie par défaut | |
| B3 | La modifier à **07:01** | |
| B4 | La modifier à **08:01** | |
| B5 | Jours : seulement **lundi** | |
| B6 | Jours : **lundi + mardi** | |
| B7 | Changer la sonnerie | |
| B8 | Désactiver l'alarme | |
| B9 | La réactiver | |
| B10 | Créer une 2ᵉ alarme à **09:30** | |
| B11 | Supprimer la 2ᵉ alarme | |

### Session C — heure, bruit blanc, minuteur
| # | Action | Heure |
|---|---|---|
| C1 | Synchroniser l'heure (si l'appli a un bouton ; sinon la reconnexion suffit) | |
| C2 | Lancer le bruit blanc (préciser lequel) | |
| C3 | Changer de bruit blanc | |
| C4 | Volume du bruit blanc +1 | |
| C5 | Minuteur de sommeil : 15 min | |
| C6 | Minuteur de sommeil : 30 min | |
| C7 | Arrêter le bruit blanc | |

Il n'est pas grave de sauter une action que l'appli ne propose pas : note-le
simplement.
