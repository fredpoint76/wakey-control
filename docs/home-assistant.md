# Piloter le Wakey depuis Home Assistant

Home Assistant n'a pas besoin de Bluetooth : il demande au Pi, en SSH, de lancer
`wakey`. Le Pi reste le seul à parler au réveil.

> Exemple non testé sur une instance Home Assistant : à adapter (nom d'hôte,
> utilisateur, chemin de la clé).

## 1. Clé SSH de Home Assistant vers le Pi

Sur la machine Home Assistant (add-on « Terminal & SSH », ou conteneur) :

```bash
mkdir -p /config/.ssh
ssh-keygen -t ed25519 -N "" -f /config/.ssh/wakey
ssh-copy-id -i /config/.ssh/wakey.pub pi@raspberrypi.local
# premier contact : enregistre la clé d'hôte du Pi dans un fichier dédié
ssh -i /config/.ssh/wakey -o UserKnownHostsFile=/config/.ssh/known_hosts pi@raspberrypi.local .local/bin/wakey info
```

Pour limiter ce que la clé permet, préfixe sa ligne dans `~/.ssh/authorized_keys`
du Pi avec `restrict,command="~/wakey/systemd/ha-wrapper.sh"` (script à créer, voir plus bas).

## 2. `configuration.yaml`

```yaml
shell_command:
  wakey_sync_time: >-
    ssh -i /config/.ssh/wakey -o UserKnownHostsFile=/config/.ssh/known_hosts
    -o BatchMode=yes pi@raspberrypi.local .local/bin/wakey sync-time
  wakey_brightness: >-
    ssh -i /config/.ssh/wakey -o UserKnownHostsFile=/config/.ssh/known_hosts
    -o BatchMode=yes pi@raspberrypi.local .local/bin/wakey brightness {{ level | int }}
  wakey_volume: >-
    ssh -i /config/.ssh/wakey -o UserKnownHostsFile=/config/.ssh/known_hosts
    -o BatchMode=yes pi@raspberrypi.local .local/bin/wakey volume {{ level | int }}
  wakey_alarm: >-
    ssh -i /config/.ssh/wakey -o UserKnownHostsFile=/config/.ssh/known_hosts
    -o BatchMode=yes pi@raspberrypi.local .local/bin/wakey alarms {{ 'enable' if enabled | bool else 'disable' }} {{ alarm | int }}
```

`.local/bin/wakey` : en SSH non interactif, `~/.local/bin` n'est pas dans le PATH.
`{{ … | int }}` empêche d'injecter autre chose qu'un nombre dans la commande.

## 3. Exemples d'automatisations

```yaml
automation:
  - alias: "Wakey : écran au minimum la nuit"
    trigger: { platform: time, at: "22:30:00" }
    action:
      - service: shell_command.wakey_brightness
        data: { level: 1 }

  - alias: "Wakey : pas d'alarme semaine pendant les congés"
    trigger: { platform: state, entity_id: input_boolean.conges }
    action:
      - service: shell_command.wakey_alarm
        data:
          alarm: 1          # numéro donné par `wakey alarms list`
          enabled: "{{ trigger.to_state.state == 'off' }}"
```

Les numéros d'alarme suivent l'ordre de `wakey alarms list` ; ils peuvent changer
si une alarme est créée ou supprimée dans l'appli.

## Wrapper facultatif (`restrict,command=`)

```sh
#!/bin/sh
# ~/wakey/systemd/ha-wrapper.sh : n'autorise que quelques commandes wakey.
set -- $SSH_ORIGINAL_COMMAND
case "$1" in wakey|*/wakey) shift ;; *) exit 1 ;; esac
case "$1 $2" in
  "sync-time "|"info "|"brightness "[1-5]|"volume "[0-9]*|"alarms enable"|"alarms disable"|"alarms list")
    exec "$HOME/.local/bin/wakey" "$@" ;;
esac
echo "commande refusée" >&2; exit 1
```

Le réveil n'accepte qu'une connexion à la fois : si le téléphone est connecté,
la commande échoue (code de retour ≠ 0, visible dans le journal de Home Assistant).
