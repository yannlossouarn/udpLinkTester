# UDP Link Tester

Petit outillage Python pour tester un lien UDP avec:
- numérotation de paquets (séquence)
- horodatage d'émission en nanosecondes
- vérification d'intégrité CRC32
- estimation de perte et statistiques de débit/latence

## Contenu du projet

- `udp_client.py`: émetteur UDP à cadence configurable
- `udp_server.py`: récepteur UDP avec validation et métriques

## Installation des scripts

### Rôle de chaque script

- `udp_server.py`:
  - rôle: reçoit les paquets UDP, vérifie leur format, contrôle le CRC32 et calcule les métriques (perte, débit, latence)
  - usage: à lancer en premier sur la machine qui joue le rôle de récepteur
- `udp_client.py`:
  - rôle: génère et envoie un flux UDP avec numéros de séquence et CRC32
  - usage: à lancer ensuite vers l'hôte et le port du serveur

### Étapes d'installation

1) Placer les scripts dans un répertoire de travail (ou cloner ce dépôt), puis se positionner dedans:

```bash
cd /chemin/vers/udpLinkTester
```

2) Vérifier la version de Python:

```bash
python3 --version
```

3) Rendre les scripts exécutables:

```bash
chmod +x udp_server.py udp_client.py
```

4) Vérifier les permissions:

```bash
ls -l udp_server.py udp_client.py
```

Vous devez voir le bit exécutable (`x`) pour le propriétaire (et selon votre politique de droits, pour groupe/autres).

### Modes de lancement

Après `chmod +x`, lancement direct:

```bash
./udp_server.py --bind 0.0.0.0 --port 9999
./udp_client.py --host 127.0.0.1 --port 9999 --pps 500
```

Sans modifier les permissions, lancement explicite via Python:

```bash
python3 udp_server.py --bind 0.0.0.0 --port 9999
python3 udp_client.py --host 127.0.0.1 --port 9999 --pps 500
```


## Prérequis

- Python 3.8+
- Réseau autorisant UDP entre client et serveur

## Protocole de paquet

Chaque datagramme contient:
1. Un en-tête binaire fixe
2. Un payload binaire

Champs de l'en-tête:
- `magic` (uint32): `0x55445031` ("UDP1")
- `version` (uint16): `1`
- `reserved` (uint16): `0`
- `seq` (uint64): numéro de séquence
- `timestamp_ns` (uint64): horodatage d'émission (ns)
- `payload_len` (uint32): taille du payload
- `crc32` (uint32): CRC calculé sur en-tête sans CRC + payload

## Utilisation

### 1) Lancer le serveur

```bash
./udp_server.py --bind 0.0.0.0 --port 9999 --report-interval 1.0
```

Options serveur:
- `--bind`: adresse d'écoute (défaut `0.0.0.0`)
- `--port`: port UDP d'écoute (défaut `9999`)
- `--bufsize`: taille maximale de réception socket (défaut `65535`)
- `--report-interval`: période d'affichage des statistiques en secondes (défaut `1.0`)

### 2) Lancer le client

```bash
./udp_client.py --host 127.0.0.1 --port 9999 --payload-size 1200 --pps 500 --count 10000
```

Options client:
- `--host`: IP ou nom DNS du serveur (obligatoire)
- `--port`: port UDP du serveur (défaut `9999`)
- `--payload-size`: taille du payload en octets (>= 1, défaut `1200`)
- `--pps`: cadence en paquets par seconde (> 0, défaut `100.0`)
- `--count`:
  - `0` = envoi continu jusqu'à interruption
  - `>0` = nombre exact de paquets envoyés

## Exemples rapides

Test local continu:
```bash
./udp_server.py --port 9999
./udp_client.py --host localhost --port 9999 --pps 500
```

Test borné dans le temps:
```bash
./udp_client.py --host 192.168.1.20 --port 9999 --pps 1000 --count 20000
```

## Méthode de test: déclencher des pertes de paquets

Cette méthode utilise `tc`/`netem` (Linux) pour injecter artificiellement de la perte sur une interface réseau.

1) Identifier l'interface réseau à tester (exemples: `wlan0`, `eth0`):

```bash
ip link
```

2) Injecter 10% de perte de paquets:

```bash
sudo tc qdisc add dev wlan0 root netem loss 10%
```

3) Lancer le serveur et le client, puis observer dans les statistiques serveur la montée de `perdus_est` et `perte`.

4) Restaurer la communication (suppression de la règle netem):

```bash
sudo tc qdisc del dev wlan0 root
```

Vérification optionnelle de l'état courant:

```bash
tc qdisc show dev wlan0
```

Notes:
- Adapter `wlan0` à votre interface réelle.
- Ces commandes sont pour Linux. Sur macOS, `tc` n'est pas disponible nativement.
- Ne pas empiler plusieurs règles `qdisc` sans les maîtriser; supprimer d'abord la règle existante si besoin.

### Variante: simulation WAN (latence + gigue)

Injecter 80 ms de latence moyenne avec 20 ms de gigue:

```bash
sudo tc qdisc add dev wlan0 root netem delay 80ms 20ms distribution normal
```

Injecter latence + gigue + 2% de pertes:

```bash
sudo tc qdisc add dev wlan0 root netem delay 80ms 20ms distribution normal loss 2%
```

Remplacer une règle existante en une commande:

```bash
sudo tc qdisc replace dev wlan0 root netem delay 80ms 20ms distribution normal loss 2%
```

Restaurer la communication:

```bash
sudo tc qdisc del dev wlan0 root
```

## Interprétation des métriques serveur

- `reçus`: paquets valides (format + CRC OK)
- `perdus_est`: estimation des pertes par trous de séquence
- `crc_err`: paquets reçus avec CRC invalide
- `malformés`: paquets invalides (taille/format/version/magic)
- `perte`: ratio estimé `perdus_est / (reçus + perdus_est)`
- `débit`: débit utile reçu (Mbit/s)
- `cadence`: paquets valides par seconde
- `lat_moy`, `lat_max`: latence aller simple approx. (si horloges client/serveur comparables)

## Signaux et arrêt propre

Les deux scripts gèrent:
- `SIGINT` (Ctrl+C)
- `SIGTERM`

À l'arrêt, un résumé final est affiché.

## Dépannage

- Aucun paquet reçu:
  - vérifier IP/port
  - vérifier firewall/ACL
  - vérifier que le serveur écoute bien sur la bonne interface
- Pertes élevées:
  - réduire `--pps`
  - réduire `--payload-size`
  - vérifier saturation CPU/réseau
- Latence incohérente:
  - synchroniser les horloges (NTP/PTP)
  - interpréter la latence comme indicateur relatif
