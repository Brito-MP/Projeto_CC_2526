"""
Mede RTT e throughput de uma ligacao TCP sob cenarios de latencia/perda
configurados no CORE. Use em dois nos: um como servidor (eco) e outro como
cliente (mede estatisticas).

Exemplo:
  servidor: python Tests/tcp_stream_test.py --role server --bind 0.0.0.0 --port 5006
  cliente : python Tests/tcp_stream_test.py --role client --host 10.0.x.y --port 5006 \
              --count 500 --payload-size 1024

Defina no CORE os efeitos de rede (delay/perda/banda) entre estes nos e
compare os tempos de RTT e throughput relatados pelo cliente.
"""

import argparse
import socket
import struct
import time
from typing import Iterable, Optional

LEN_STRUCT = struct.Struct("!I")  # tamanho do payload
PAYLOAD_STRUCT = struct.Struct("!Id")  # seq (uint32), send_ts (double)


def percentile(values: Iterable[float], p: float) -> Optional[float]:
    items = list(values)
    if not items:
        return None
    items.sort()
    k = int((len(items) - 1) * p / 100)
    return items[k]


def recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    chunks = []
    remaining = n
    while remaining > 0:
        chunk = sock.recv(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def run_server(bind: str, port: int, recv_timeout: float, once: bool) -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((bind, port))
    srv.listen(1)
    print(f"[server] a escuta em {bind}:{port}")

    while True:
        conn, addr = srv.accept()
        conn.settimeout(recv_timeout)
        print(f"[server] ligacao de {addr}")
        served = 0
        try:
            while True:
                header = recv_exact(conn, LEN_STRUCT.size)
                if header is None:
                    break
                (length,) = LEN_STRUCT.unpack(header)
                payload = recv_exact(conn, length)
                if payload is None:
                    break
                conn.sendall(header + payload)  # eco
                served += 1
        finally:
            conn.close()
            print(f"[server] conexao terminada ({served} mensagens ecoadas)")
        if once:
            break


def run_client(host: str, port: int, count: int, payload_size: int, recv_timeout: float) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(recv_timeout)
    sock.connect((host, port))
    print(f"[client] ligado a {host}:{port} | {count} mensagens | {payload_size}B payload")

    body_padding = b"x" * max(0, payload_size - PAYLOAD_STRUCT.size)
    rtts = []
    bytes_total = 0
    start = time.time()

    for seq in range(count):
        send_ts = time.time()
        payload = PAYLOAD_STRUCT.pack(seq, send_ts) + body_padding
        frame = LEN_STRUCT.pack(len(payload)) + payload
        sock.sendall(frame)
        bytes_total += len(frame)

        header = recv_exact(sock, LEN_STRUCT.size)
        if header is None:
            print(f"[client] conexao fechada antes de eco para seq={seq}")
            break
        (length,) = LEN_STRUCT.unpack(header)
        echoed = recv_exact(sock, length)
        if echoed is None:
            print(f"[client] conexao fechada durante eco para seq={seq}")
            break

        now = time.time()
        _, sent_ts = PAYLOAD_STRUCT.unpack_from(echoed)
        rtts.append(now - sent_ts)

    elapsed = time.time() - start
    sock.close()

    throughput_mbps = (bytes_total * 8 / 1e6) / elapsed if elapsed > 0 else 0

    print("\n[client] Estatisticas")
    print(f"- Mensagens concluidas: {len(rtts)} / {count}")
    print(f"- Duracao: {elapsed:.2f}s")
    print(f"- Throughput util (aprox.): {throughput_mbps:.2f} Mbit/s")

    if rtts:
        p50 = percentile(rtts, 50)
        p95 = percentile(rtts, 95)
        p99 = percentile(rtts, 99)
        print("- RTT (ms): "
              f"mediana={p50*1e3:.2f}, p95={p95*1e3:.2f}, p99={p99*1e3:.2f}")
    else:
        print("- RTT: sem amostras")


def main():
    parser = argparse.ArgumentParser(
        description="Teste de RTT/throughput TCP para cenarios de latencia/perda no CORE."
    )
    parser.add_argument("--role", choices=["server", "client"], required=True)
    parser.add_argument("--bind", default="0.0.0.0", help="Endereco de escuta (server).")
    parser.add_argument("--host", help="Destino do servidor (client).")
    parser.add_argument("--port", type=int, default=5006, help="Porta TCP.")
    parser.add_argument("--count", type=int, default=500, help="Numero de mensagens (client).")
    parser.add_argument("--payload-size", type=int, default=1024, help="Tamanho do payload (client).")
    parser.add_argument(
        "--recv-timeout",
        type=float,
        default=5.0,
        help="Timeout de rececao/eco em segundos.",
    )
    parser.add_argument(
        "--serve-one",
        action="store_true",
        help="Termina apos a primeira conexao (server).",
    )
    args = parser.parse_args()

    if args.role == "server":
        run_server(args.bind, args.port, args.recv_timeout, args.serve_one)
    else:
        if not args.host:
            raise SystemExit("Client requer --host com o IP do servidor.")
        run_client(args.host, args.port, args.count, args.payload_size, args.recv_timeout)


if __name__ == "__main__":
    main()
