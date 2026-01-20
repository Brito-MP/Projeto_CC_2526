import sys, os, argparse, time, socket, threading

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

from CORE_Topology.network_topology import TOPOLOGY
from missionlink_format import decode_missionlink_bytes, TOTAL_SIZE

LISTEN_PORT_DEFAULT = 5005
CLEANUP_SEC = 60
MOTHERSHIP_ID = "MotherShip"  # ajusta se o id na TOPOLOGY for diferente

def is_ipv4(s):
    try:
        parts = str(s).split(".")
        return len(parts) == 4 and all(0 <= int(p) < 256 for p in parts)
    except Exception:
        return False

def find_next_hop(node_id, target_id=MOTHERSHIP_ID):
    # BFS para encontrar caminho node_id -> target_id; devolve next hop id ou None
    if node_id == target_id:
        return None
    from collections import deque
    q = deque([[node_id]])
    seen = {node_id}
    while q:
        path = q.popleft()
        last = path[-1]
        neighbors = TOPOLOGY.get(last, {}).get("neighbors", [])
        for n in neighbors:
            if n in seen:
                continue
            seen.add(n)
            newp = list(path) + [n]
            if n == target_id:
                # next hop é o segundo no caminho
                return newp[1]
            q.append(newp)
    return None

def parse_ml_header(data_bytes):
    if len(data_bytes) != TOTAL_SIZE:
        return None, None
    try:
        decoded = decode_missionlink_bytes(data_bytes)
        seq = decoded.get("seq")
        rover_id = decoded.get("rover_id")
        return (str(seq) if seq is not None else None, rover_id)
    except Exception:
        return None, None

class UDPSatelliteRelay:
    def __init__(self, node_id, listen_port=LISTEN_PORT_DEFAULT):
        if node_id not in TOPOLOGY:
            raise ValueError(f"node_id '{node_id}' not in TOPOLOGY")
        self.node_id = node_id
        self.cfg = TOPOLOGY[node_id]
        self.neighbors = self.cfg.get("neighbors", {})
        self.next_hop = self.cfg.get("next_hop")

        # bind em 0.0.0.0 se o host na TOPOLOGY não for um IPv4 válido.
        host = self.cfg.get("host", self.cfg.get("bind_ip", "0.0.0.0"))
        if isinstance(host, str) and "/" in host:
            host = host.split("/", 1)[0]
        if not is_ipv4(host):
            host = "0.0.0.0"
        self.listen_addr = (host, listen_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(self.listen_addr)
        self.sock.settimeout(0.5)
        # seq_str -> (origin_addr, timestamp)
        self.map = {}
        self.routes = {}
        self.lock = threading.Lock()
        self.running = True
        t = threading.Thread(target=self._cleanup_loop, daemon=True)
        t.start()
        print(f"[relay {self.node_id}] UDP relay listening on {self.listen_addr}")

    def _cleanup_loop(self):
        while self.running:
            now = time.time()
            with self.lock:
                keys = [k for k,v in self.map.items() if now - v[1] > CLEANUP_SEC]
                for k in keys:
                    self.map.pop(k, None)
                route_keys = [k for k,v in self.routes.items() if now - v[1] > CLEANUP_SEC]
                for k in route_keys:
                    self.routes.pop(k, None)
            time.sleep(5)

    def stop(self):
        self.running = False
        try:
            self.sock.close()
        except:
            pass

    def _neighbor_by_ip(self, ip_addr):
        for neighbor_id, info in self.neighbors.items():
            if info.get("ip") == ip_addr:
                return neighbor_id
        return None

    def _remember_rover_route(self, rover_id, neighbor_id, addr):
        if not rover_id or not neighbor_id:
            return
        if neighbor_id in (self.next_hop, MOTHERSHIP_ID):
            return
        with self.lock:
            self.routes[rover_id] = (addr, time.time())

    def _route_to_rover(self, rover_id):
        with self.lock:
            entry = self.routes.get(rover_id)
        return entry[0] if entry else None

    def forward_to_next_hop(self, data, src_addr):
        target_id = self.next_hop or find_next_hop(self.node_id)
        candidates = []
        if target_id and target_id in self.neighbors:
            candidates.append(target_id)
        else:
            candidates.extend(self.neighbors.keys())

        origin_ip = src_addr[0] if src_addr else None
        for neighbor_id in candidates:
            info = self.neighbors.get(neighbor_id)
            if not info:
                continue
            dst_ip = info.get("ip")
            if not dst_ip or dst_ip == origin_ip:
                continue
            try:
                self.sock.sendto(data, (dst_ip, LISTEN_PORT_DEFAULT))
                print(f"[{self.node_id}] forward -> {neighbor_id} ({dst_ip}:{LISTEN_PORT_DEFAULT})")
                return
            except Exception as e:
                print(f"[{self.node_id}] erro ao enviar para {neighbor_id}: {e}")
        print(f"[{self.node_id}] sem destino válido para encaminhar pacote.")

    def handle_packet(self, data, addr):
        if not data:
            return
        # ACK handling: format "ACK:<seq>"
        if data.startswith(b"ACK:"):
            seq = data.split(b":",1)[1].strip().decode(errors="ignore")
            with self.lock:
                origin = self.map.pop(seq, None)
            if origin:
                try:
                    self.sock.sendto(data, origin[0])
                    print(f"[{self.node_id}] ACK:{seq} encaminhado para {origin[0]}")
                except:
                    pass
            else:
                # se não temos mapeamento, envia para next hop (pode propagar para iniciar reencaminho)
                self.forward_to_next_hop(data, addr)
            return

        neighbor_id = self._neighbor_by_ip(addr[0]) if addr else None

        # texto ML normal: extrai seq/rover
        seq, rover_id = parse_ml_header(data)
        if seq:
            with self.lock:
                self.map[seq] = (addr, time.time())
        if rover_id:
            self._remember_rover_route(rover_id, neighbor_id, addr)

        # vindo da direção da MotherShip? então encaminhar para o rover conhecido
        if rover_id and neighbor_id in (self.next_hop, MOTHERSHIP_ID):
            target = self._route_to_rover(rover_id)
            if target:
                try:
                    self.sock.sendto(data, target)
                    print(f"[{self.node_id}] deliver rover {rover_id} via {target[0]}:{target[1]}")
                    return
                except Exception as e:
                    print(f"[{self.node_id}] erro ao enviar para rover {rover_id}: {e}")

        # caso contrário, encaminha para MotherShip
        self.forward_to_next_hop(data, addr)

    def run(self):
        try:
            while self.running:
                try:
                    data, addr = self.sock.recvfrom(65535)
                except socket.timeout:
                    continue
                except Exception:
                    break
                self.handle_packet(data, addr)
        finally:
            self.stop()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node-id", required=True, help="node id exactly as in TOPOLOGY")
    parser.add_argument("--port", type=int, default=LISTEN_PORT_DEFAULT)
    args = parser.parse_args()
    relay = UDPSatelliteRelay(args.node_id, args.port)
    try:
        relay.run()
    except KeyboardInterrupt:
        relay.stop()
