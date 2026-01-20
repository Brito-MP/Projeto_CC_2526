"""
Ferramenta simples para medir fiabilidade e latencia de UDP entre dois nos
na topologia CORE. Use um no como recetor e outro como emissor e aplique
os cenarios de rede (delay/perda/jitter) no link entre eles.

Exemplo de execucao (numa shell em cada no):
  recetor: python Tests/udp_reliability_test.py --role receiver --bind 0.0.0.0 --port 5005
  emissor: python Tests/udp_reliability_test.py --role sender --target 10.0.x.y --port 5005 --count 1000 --rate 200 --packet-size 512

Depois de configurar no CORE os efeitos de rede (e.g., delay 120 ms, jitter
30 ms, loss 5%), compare as estatisticas impressas pelo recetor.
"""

import argparse
import socket
import struct
import time
from typing import Iterable, Optional

HEADER_STRUCT = struct.Struct("!Qd")  # seq (uint64), send_ts (double)
END_TOKEN = b"END"


def percentile(values: Iterable[float], p: float) -> Optional[float]:
    items = list(values)
    if not items:
        return None
    items.sort()
    k = int((len(items) - 1) * p / 100)
    return items[k]


def run_receiver(bind: str, port: int, idle_timeout: float) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((bind, port))
    sock.settimeout(idle_timeout)

    seen = set()
    duplicates = 0
    latencies = []
    max_seq = -1
    last_rx = time.time()
    start = last_rx

    print(f"[receiver] a escuta em {bind}:{port} (timeout inatividade: {idle_timeout}s)")

    while True:
        try:
            data, _ = sock.recvfrom(65535)
            last_rx = time.time()
        except socket.timeout:
            if time.time() - last_rx > idle_timeout:
                print("[receiver] timeout por inatividade; a terminar.")
                break
            continue

        if data == END_TOKEN:
            print("[receiver] END recebido; a terminar captura.")
            break

        if len(data) < HEADER_STRUCT.size:
            continue

        seq, sent_ts = HEADER_STRUCT.unpack_from(data)
        max_seq = max(max_seq, seq)
        if seq in seen:
            duplicates += 1
        else:
            seen.add(seq)
        if sent_ts > 0:
            latencies.append(last_rx - sent_ts)

    elapsed = last_rx - start if last_rx > start else 0
    expected = max_seq + 1 if max_seq >= 0 else 0
    lost = max(0, expected - len(seen))
    loss_pct = (lost / expected * 100) if expected else 0

    print("\n[receiver] Estatisticas")
    print(f"- Pacotes recebidos: {len(seen)}")
    print(f"- Duplicados: {duplicates}")
    print(f"- Perdidos (estimado): {lost} / {expected} ({loss_pct:.2f}%)")
    print(f"- Duracao da captura: {elapsed:.2f}s")

    if latencies:
        p50 = percentile(latencies, 50)
        p95 = percentile(latencies, 95)
        p99 = percentile(latencies, 99)
        print("- Latencia one-way (ms): "
              f"mediana={p50*1e3:.2f}, p95={p95*1e3:.2f}, p99={p99*1e3:.2f}")
    else:
        print("- Latencia: sem amostras (timestamp em falta nos pacotes)")


def run_sender(target: str, port: int, count: int, rate: float, packet_size: int) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    payload_len = max(0, packet_size - HEADER_STRUCT.size)
    payload = b"x" * payload_len
    interval = 1.0 / rate if rate > 0 else 0.0

    print(f"[sender] envio para {target}:{port} | {count} pacotes | "
          f"{packet_size}B cada | taxa alvo {rate} pps")

    start = time.time()
    for seq in range(count):
        send_ts = time.time()
        packet = HEADER_STRUCT.pack(seq, send_ts) + payload
        sock.sendto(packet, (target, port))
        if interval:
            sleep_for = (send_ts + interval) - time.time()
            if sleep_for > 0:
                time.sleep(sleep_for)

    # sinal de fim (enviado algumas vezes para garantir chegada)
    for _ in range(3):
        sock.sendto(END_TOKEN, (target, port))
        time.sleep(0.1)

    elapsed = time.time() - start
    pps = count / elapsed if elapsed > 0 else 0
    print(f"[sender] concluido em {elapsed:.2f}s ({pps:.1f} pps efetivos)")


def main():
    parser = argparse.ArgumentParser(
        description="Teste de fiabilidade UDP para cenarios de latencia/perda configurados no CORE."
    )
    parser.add_argument("--role", choices=["sender", "receiver"], required=True)
    parser.add_argument("--bind", default="0.0.0.0", help="Endereco de escuta (receiver).")
    parser.add_argument("--target", help="Destino (sender).")
    parser.add_argument("--port", type=int, default=5005, help="Porta UDP.")
    parser.add_argument("--count", type=int, default=500, help="Numero de pacotes a enviar.")
    parser.add_argument("--rate", type=float, default=200.0, help="Pacotes por segundo (sender).")
    parser.add_argument("--packet-size", type=int, default=512, help="Tamanho total do pacote em bytes.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Tempo de inatividade para terminar o receiver (s).",
    )
    args = parser.parse_args()

    if args.role == "receiver":
        run_receiver(args.bind, args.port, args.timeout)
    else:
        if not args.target:
            raise SystemExit("Sender requer --target com o IP do recetor.")
        run_sender(args.target, args.port, args.count, args.rate, args.packet_size)


if __name__ == "__main__":
    main()
