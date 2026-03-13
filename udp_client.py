#!/usr/bin/env python3

"""
udp_client.py - Générateur de flux UDP avec séquence et CRC32.

Cartouche:
- Rôle: émet un flux UDP à cadence contrôlée pour tester un lien réseau.
- Protocole: en-tête binaire custom (magic, version, séquence, timestamp, taille, crc32).
- Entrées: options CLI (hôte, port, taille payload, pps, nombre de paquets).
- Sorties: statistiques d'émission périodiques puis résumé final.

Codes et valeurs importantes:
- magic: 0x55445031 (signature de protocole, ASCII "UDP1").
- version: 1 (version de format de paquet).
- count: 0 pour émission continue, >0 pour nombre fixe de paquets.
- pps: >0 (paquets par seconde).
- payload-size: >=1 octet.
"""

import argparse
import os
import socket
import struct
import time
import zlib
import signal
import sys
from typing import Final

MAGIC: Final[int] = 0x55445031  # "UDP1"
VERSION: Final[int] = 1

# Format de l'en-tête sans CRC :
# magic      : uint32
# version    : uint16
# reserved   : uint16
# seq        : uint64
# timestamp  : uint64 (ns)
# payloadlen : uint32
HEADER_NO_CRC_FMT: Final[str] = "!I H H Q Q I"
HEADER_NO_CRC_SIZE: Final[int] = struct.calcsize(HEADER_NO_CRC_FMT)

# En-tête complet :
# + crc32    : uint32
HEADER_FMT: Final[str] = "!I H H Q Q I I"
HEADER_SIZE: Final[int] = struct.calcsize(HEADER_FMT)


running = True


def handle_signal(signum, frame):
    """Demande l'arrêt propre de la boucle d'émission.

    Valeurs possibles de signum (configuration actuelle):
    - signal.SIGINT
    - signal.SIGTERM
    """
    global running
    running = False


def build_packet(seq: int, payload: bytes) -> bytes:
    """Construit un paquet UDP complet (en-tête + payload).

    Args:
        seq: Numéro de séquence monotone croissant (uint64 attendu).
        payload: Charge utile brute (bytes), de longueur >= 1.

    Returns:
        bytes: Paquet final sérialisé avec CRC32 dans l'en-tête.
    """
    timestamp_ns = time.time_ns()
    header_wo_crc = struct.pack(
        HEADER_NO_CRC_FMT,
        MAGIC,
        VERSION,
        0,
        seq,
        timestamp_ns,
        len(payload),
    )
    crc = zlib.crc32(header_wo_crc + payload) & 0xFFFFFFFF
    header = struct.pack(
        HEADER_FMT,
        MAGIC,
        VERSION,
        0,
        seq,
        timestamp_ns,
        len(payload),
        crc,
    )
    return header + payload


def main():
    """Point d'entrée CLI du client.

    Contraintes et valeurs des options:
    - --host: adresse IP ou nom DNS du serveur UDP.
    - --port: entier 1..65535 (par défaut 9999).
    - --payload-size: entier >= 1 (par défaut 1200).
    - --pps: réel > 0 (par défaut 100.0).
    - --count:
      - 0: émission continue jusqu'au signal d'arrêt.
      - >0: nombre fixe de paquets à émettre.
    """
    parser = argparse.ArgumentParser(description="Client UDP de génération de flux avec séquence + CRC32")
    parser.add_argument("--host", required=True, help="Adresse IP ou nom du serveur")
    parser.add_argument("--port", type=int, default=9999, help="Port UDP du serveur")
    parser.add_argument("--payload-size", type=int, default=1200, help="Taille du payload en octets")
    parser.add_argument("--pps", type=float, default=100.0, help="Paquets par seconde")
    parser.add_argument("--count", type=int, default=0, help="Nombre de paquets à envoyer (0 = infini)")
    args = parser.parse_args()

    if args.payload_size < 1:
        print("payload-size doit être >= 1", file=sys.stderr)
        sys.exit(1)

    if args.pps <= 0:
        print("pps doit être > 0", file=sys.stderr)
        sys.exit(1)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    target = (args.host, args.port)

    interval = 1.0 / args.pps
    seq = 0
    sent = 0
    start = time.time()
    next_send = start

    # Payload fixe mais déterministe
    base_payload = os.urandom(args.payload_size)

    print(f"Envoi UDP vers {args.host}:{args.port}")
    print(f"Payload : {args.payload_size} octets")
    print(f"Cadence : {args.pps} paquets/s")
    if args.count == 0:
        print("Mode    : continu")
    else:
        print(f"Mode    : {args.count} paquets")

    while running and (args.count == 0 or sent < args.count):
        now = time.time()
        if now < next_send:
            time.sleep(next_send - now)

        packet = build_packet(seq, base_payload)
        sock.sendto(packet, target)

        sent += 1
        seq += 1
        next_send += interval

        if sent % 1000 == 0:
            elapsed = time.time() - start
            rate = sent / elapsed if elapsed > 0 else 0
            print(f"[client] envoyés={sent} seq={seq-1} débit={rate:.1f} pkt/s")

    elapsed = time.time() - start
    rate = sent / elapsed if elapsed > 0 else 0
    print(f"\nArrêt client. Total envoyés={sent}, durée={elapsed:.2f}s, débit moyen={rate:.1f} pkt/s")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    main()