import sys
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

import socket
import threading
import time

from telemetry_format import TOTAL_SIZE
from CORE_Topology.network_topology import TOPOLOGY

HEARTBEAT_INTERVAL = 5
LOSS_WEIGHT_MS = 500.0  # penalização por taxa de perda ao ordenar rotas
ACK = b"\xAA"
NACK = b"\x00"


def recv_exact(conn, size):
    """Receive exactly `size` bytes or return None if the peer closes."""
    data = b""
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            return None
        data += chunk
    return data


class SatelliteNode:
    def __init__(self, node_id: str):
        if node_id not in TOPOLOGY:
            raise ValueError(f"Nó '{node_id}' não encontrado na topologia.")

        cfg = TOPOLOGY[node_id]
        self.id = node_id
        self.host = cfg.get("bind_ip", "0.0.0.0")
        self.port = cfg["port"]
        self.neighbors = cfg["neighbors"]
        self.next_hop = cfg.get("next_hop")

        self.routing_table = {}
        for neighbor_id, info in self.neighbors.items():
            if info["type"] in ("satellite", "mothership"):
                self.routing_table[neighbor_id] = {
                    "latency": float("inf"),
                    "success": 0,
                    "fail": 0,
                }

        self.lock = threading.Lock()
        self.forward_sockets: dict[str, socket.socket] = {}
        self.forward_locks = {neighbor_id: threading.Lock() for neighbor_id in self.neighbors}

    def heartbeat(self):
        while True:
            for neighbor_id, info in self.neighbors.items():
                if info["type"] not in ("satellite", "mothership"):
                    continue

                start = time.time()
                try:
                    with socket.create_connection(
                        (info["ip"], info["port"]), timeout=2
                    ):
                        latency = (time.time() - start) * 1000
                        with self.lock:
                            self.routing_table[neighbor_id]["latency"] = latency
                        print(f"[{self.id}] Latência → {neighbor_id}: {latency:.1f} ms")
                except Exception:
                    with self.lock:
                        self.routing_table[neighbor_id]["latency"] = float("inf")
            time.sleep(HEARTBEAT_INTERVAL)

    def _route_candidates(self):
        with self.lock:
            metrics = self.routing_table.copy()

        ordered = []

        if self.next_hop and self.next_hop in self.neighbors:
            ordered.append(self.next_hop)

        def score(nid):
            m = metrics[nid]
            lat = m.get("latency", float("inf"))
            success = m.get("success", 0)
            fail = m.get("fail", 0)
            loss_rate = fail / max(1, success + fail)
            if lat == float("inf"):
                return float("inf")
            return lat + loss_rate * LOSS_WEIGHT_MS

        remaining = sorted(
            (n for n in metrics if n not in ordered),
            key=lambda nid: score(nid),
        )
        ordered.extend(remaining)
        return ordered

    def _close_neighbor_conn(self, neighbor_id):
        sock = self.forward_sockets.pop(neighbor_id, None)
        if sock:
            try:
                sock.close()
            except OSError:
                pass

    def _get_or_connect_neighbor(self, neighbor_id):
        sock = self.forward_sockets.get(neighbor_id)
        if sock:
            return sock

        info = self.neighbors[neighbor_id]
        try:
            sock = socket.create_connection((info["ip"], info["port"]), timeout=3)
            self.forward_sockets[neighbor_id] = sock
            print(f"[{self.id}] Canal estabelecido com {neighbor_id}")
            return sock
        except OSError as exc:
            print(f"[{self.id}] Não foi possível ligar a {neighbor_id}: {exc}")
            return None

    def forward_payload(self, payload: bytes):
        for neighbor_id in self._route_candidates():
            lock = self.forward_locks[neighbor_id]
            with lock:
                conn = self._get_or_connect_neighbor(neighbor_id)
                if not conn:
                    continue

                try:
                    conn.sendall(payload)
                    ack = recv_exact(conn, 1)
                    if ack:
                        if ack == ACK:
                            with self.lock:
                                m = self.routing_table.get(neighbor_id, {})
                                m["success"] = m.get("success", 0) + 1
                                m["fail"] = max(0, m.get("fail", 0) - 1)
                                self.routing_table[neighbor_id] = m
                        print(f"[{self.id}] Encaminhou pacote → {neighbor_id}")
                        return ack
                    else:
                        raise ConnectionError("ack vazio do next hop")
                except OSError as exc:
                    print(f"[{self.id}] Falha ao encaminhar para {neighbor_id}: {exc}")
                    with self.lock:
                        m = self.routing_table.get(neighbor_id, {})
                        m["fail"] = m.get("fail", 0) + 1
                        self.routing_table[neighbor_id] = m
                    self._close_neighbor_conn(neighbor_id)
        return None

    def handle_connection(self, conn, addr):
        print(f"[{self.id}] Ligação recebida de {addr}")
        try:
            while True:
                payload = recv_exact(conn, TOTAL_SIZE)
                if not payload:
                    break

                ack = self.forward_payload(payload)
                conn.sendall(ack if ack else NACK)
        finally:
            conn.close()
            #print(f"[{self.id}] Conexão encerrada: {addr}")

    def start_server(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.host, self.port))
        server.listen(8)
        neighbor_list = ", ".join(self.neighbors.keys())
        print(f"[{self.id}] Ativo em {self.port} vizinhos: {neighbor_list}")

        threading.Thread(target=self.heartbeat, daemon=True).start()

        while True:
            conn, addr = server.accept()
            threading.Thread(
                target=self.handle_connection, args=(conn, addr), daemon=True
            ).start()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python satellite_node.py <satellite_id>")
        sys.exit(1)

    node_id = sys.argv[1]
    node = SatelliteNode(node_id)
    node.start_server()
