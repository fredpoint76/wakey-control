# Session A — 2026-12-05, 16:47–17:01 (heure du téléphone)

Fichier : `session-A.btsnoop` (Galaxy S23, extrait du bugreport `wakey-session-A.zip`).

Notes de l'utilisateur : script A suivi à peu près ; ensuite des alarmes existantes
activées et désactivées (script B, sans création ni suppression d'alarme, sans
modification des heures demandées) ; script C pas fait. Heures non notées.

Recoupement avec la capture :

| Heure | Trafic | Action probable |
|---|---|---|
| 16:49:33 | `01 83` état, `01 81` mise à l'heure | A1 ouverture de l'appli |
| 16:50:12–16:51:34 | `01 82` 3, 5, 1, 1, 1, 2, 3, 4, 5, puis validation 5 | A2–A5 luminosité |
| 16:51:49 | `01 81` + `01 83` | réouverture de l'appli ou de l'écran |
| 16:52:06–16:52:12 | `01 82` 5, 3, 4, validation 4 | luminosité de nouveau |
| 16:52:14–16:52:24 | `01 86` 1/0, `01 85` 0/1 | interrupteurs hors script |
| 16:53:01–16:53:51 | `03 81` aperçu de sonnerie, `03 84` volume 16, 17, 19, 0, 31, 14 | A6–A7 volume |
| 16:54:02–16:54:25 | `02 84` ×5, `02 89` | script B : bascules d'alarmes + une modification |
| 16:54:34 | `01 84` | fermeture de l'appli |
