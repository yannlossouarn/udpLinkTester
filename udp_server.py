#!/usr/bin/env python3

"""
udp_server.py - Récepteur UDP avec vérification d'intégrité et estimation de perte.

Cartouche:
- Rôle: reçoit des paquets UDP, valide le format, le CRC32 et les séquences.
- Protocole: en-tête binaire custom compatible avec udp_client.py.
- Entrées: options CLI (bind, port, bufsize, report-interval).
- Sorties: métriques périodiques (perte, débit, cadence, latence) et bilan final.

Codes et valeurs importantes:
- Erreurs parse_packet:
    - too_short: datagramme plus petit que HEADER_SIZE.
    - bad_magic: signature protocole différente de MAGIC.
    - bad_version: version différente de VERSION.
    - bad_length: taille payload incohérente avec le champ payload_len.
    - bad_crc: CRC32 invalide.
- report-interval: réel > 0 (secondes entre deux rapports).
"""

import argparse
import socket
import struct
import time
import zlib
import signal
from typing import Final, Literal

MAGIC: Final[int] = 0x55445031
VERSION: Final[int] = 1

HEADER_NO_CRC_FMT: Final[str] = "!I H H Q Q I"
HEADER_NO_CRC_SIZE: Final[int] = struct.calcsize(HEADER_NO_CRC_FMT)

HEADER_FMT: Final[str] = "!I H H Q Q I I"
HEADER_SIZE: Final[int] = struct.calcsize(HEADER_FMT)

PacketParseError = Literal["too_short", "bad_magic", "bad_version", "bad_length", "bad_crc"]

running = True


def handle_signal(signum, frame):
    """Demande l'arrêt propre de la boucle de réception.

    Valeurs possibles de signum (configuration actuelle):
    - signal.SIGINT
    - signal.SIGTERM
    """
    global running
    running = False


def parse_packet(data: bytes):
    """Valide et décode un datagramme UDP selon le protocole attendu.

    Args:
        data: Datagramme brut reçu via socket UDP.

    Returns:
        tuple[dict | None, PacketParseError | None]:
        - (packet, None) si la trame est valide.
        - (None, code_erreur) sinon.

    Clés possibles de packet:
    - seq: int (uint64)
    - timestamp_ns: int (uint64, nanosecondes)
    - payload_len: int (uint32)
    - payload: bytes
    """
    if len(data) < HEADER_SIZE:
        return None, "too_short"

    magic, version, reserved, seq, ts_ns, payload_len, recv_crc = struct.unpack(
        HEADER_FMT, data[:HEADER_SIZE]
    )

    if magic != MAGIC:
        return None, "bad_magic"

    if version != VERSION:
        return None, "bad_version"

    payload = data[HEADER_SIZE:]

    if len(payload) != payload_len:
        return None, "bad_length"

    header_wo_crc = struct.pack(
        HEADER_NO_CRC_FMT,
        magic,
        version,
        reserved,
        seq,
        ts_ns,
        payload_len,
    )

    calc_crc = zlib.crc32(header_wo_crc + payload) & 0xFFFFFFFF

    if calc_crc != recv_crc:
        return None, "bad_crc"

    return {
        "seq": seq,
        "timestamp_ns": ts_ns,
        "payload_len": payload_len,
        "payload": payload,
    }, None


def main():
    """Point d'entrée CLI du serveur.

    Contraintes et valeurs des options:
    - --bind: adresse d'écoute (ex. 0.0.0.0, 127.0.0.1).
    - --port: entier 1..65535 (par défaut 9999).
    - --bufsize: entier >= HEADER_SIZE (par défaut 65535).
    - --report-interval: réel > 0 (par défaut 1.0 seconde).
    """
    parser = argparse.ArgumentParser(description="Serveur UDP avec détection de perte de paquets et vérification CRC32")
    parser.add_argument("--bind", default="0.0.0.0", help="Adresse d'écoute")
    parser.add_argument("--port", type=int, default=9999, help="Port UDP d'écoute")
    parser.add_argument("--bufsize", type=int, default=65535, help="Taille max de réception")
    parser.add_argument("--report-interval", type=float, default=1.0, help="Intervalle de rapport en secondes")
    args = parser.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.bind, args.port))
    sock.settimeout(0.5)

    print(f"Serveur UDP à l'écoute sur {args.bind}:{args.port}")

    first_seq = None
    last_seq = None
    received_ok = 0
    lost_estimated = 0
    crc_errors = 0
    malformed = 0
    bytes_received = 0
    start = time.time()
    last_report = start
    last_sender = None
    latency_samples = []

    while running:
        try:
            data, addr = sock.recvfrom(args.bufsize)
        except socket.timeout:
            data = None
        except KeyboardInterrupt:
            break

        now = time.time()

        if data is not None:
            last_sender = addr
            pkt, err = parse_packet(data)

            if err is not None:
                if err == "bad_crc":
                    crc_errors += 1
                else:
                    malformed += 1
            else:
                seq = pkt["seq"]
                received_ok += 1
                bytes_received += len(data)

                # Détection des pertes par trou dans les numéros de séquence
                if first_seq is None:
                    first_seq = seq
                    last_seq = seq
                else:
                    if seq > last_seq + 1:
                        lost_estimated += (seq - last_seq - 1)
                    elif seq <= last_seq:
                        # Paquet en retard / désordre / duplicata
                        # On ne le compte pas comme perdu ; on signale juste implicitement.
                        pass
                    last_seq = max(last_seq, seq)

                # Latence approximative à sens unique si horloges comparables
                send_ts_ns = pkt["timestamp_ns"]
                one_way_ms = (time.time_ns() - send_ts_ns) / 1_000_000
                latency_samples.append(one_way_ms)
                if len(latency_samples) > 2000:
                    latency_samples = latency_samples[-1000:]

        if now - last_report >= args.report_interval:
            elapsed = now - start
            total_seen = received_ok + lost_estimated
            loss_pct = (lost_estimated / total_seen * 100.0) if total_seen > 0 else 0.0
            bitrate = (bytes_received * 8 / elapsed) if elapsed > 0 else 0.0
            pkt_rate = (received_ok / elapsed) if elapsed > 0 else 0.0

            if latency_samples:
                avg_latency = sum(latency_samples) / len(latency_samples)
                max_latency = max(latency_samples)
            else:
                avg_latency = 0.0
                max_latency = 0.0

            sender_text = f"{last_sender[0]}:{last_sender[1]}" if last_sender else "aucun"

            print(
                "[serveur] "
                f"source={sender_text} "
                f"reçus={received_ok} "
                f"perdus_est={lost_estimated} "
                f"crc_err={crc_errors} "
                f"malformés={malformed} "
                f"perte={loss_pct:.3f}% "
                f"débit={bitrate/1_000_000:.3f} Mbit/s "
                f"cadence={pkt_rate:.1f} pkt/s "
                f"lat_moy={avg_latency:.2f} ms "
                f"lat_max={max_latency:.2f} ms"
            )

            last_report = now

    elapsed = time.time() - start
    total_seen = received_ok + lost_estimated
    loss_pct = (lost_estimated / total_seen * 100.0) if total_seen > 0 else 0.0

    print("\nArrêt serveur.")
    print(f"Durée            : {elapsed:.2f} s")
    print(f"Paquets reçus OK : {received_ok}")
    print(f"Paquets perdus   : {lost_estimated}")
    print(f"Erreurs CRC      : {crc_errors}")
    print(f"Paquets malformés: {malformed}")
    print(f"Taux de perte    : {loss_pct:.3f} %")


if __name__ == "__main__":
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    main()