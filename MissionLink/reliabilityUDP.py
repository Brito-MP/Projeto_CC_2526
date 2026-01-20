# reliability.py
import socket, time, threading
from collections import deque
# Timeouts mais folgados para caminhos com perdas/latência
DEFAULT_TIMEOUT = 1.0
MAX_RETRIES = 12
ACK_REPEATS = 5

class ReliableUDPSocket:
    def __init__(self, bind_addr=None, recv_timeout=DEFAULT_TIMEOUT):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if bind_addr:
            self.sock.bind(bind_addr)
        self.sock.settimeout(recv_timeout)
        self._lock = threading.Lock()
        self._buffer_lock = threading.Lock()
        self._buffer = deque()
        self.seen = {}

    def send_with_retry(self, payload: bytes, addr, seq: int):
        ack_token = f"ACK:{seq}".encode()
        for attempt in range(1, MAX_RETRIES + 1):
            self.sock.sendto(payload, addr)
            # Aumenta espera progressivamente (ex: 1s, 1s, 1.5s, 1.5s, 2s...)
            attempt_timeout = min(DEFAULT_TIMEOUT * (1 + (attempt // 2) * 0.5), 3.0)
            self.sock.settimeout(attempt_timeout)
            while True:
                try:
                    data, from_addr = self.sock.recvfrom(4096)
                except socket.timeout:
                    break

                if data.startswith(ack_token):
                    return True
                else:
                    self._enqueue_buffer(data, from_addr)
            # Pequena pausa antes da próxima tentativa ajuda a evitar rajadas
            time.sleep(0.05 * attempt)
        return False

    def recv_any(self):
        buffered = self._dequeue_buffer()
        if buffered:
            return buffered
        try:
            data, addr = self.sock.recvfrom(4096)
            return data, addr
        except socket.timeout:
            return None, None  # <- sem crash

    def send_ack(self, addr, seq: int, repeats: int = ACK_REPEATS):
        """Envia ACK várias vezes para mitigar perdas em ligações ruidosas."""
        token = f"ACK:{seq}".encode()
        for i in range(max(1, repeats)):
            try:
                self.sock.sendto(token, addr)
            except Exception:
                pass
            time.sleep(0.02)

    def is_duplicate(self, addr, seq: int) -> bool:
        key = (addr, seq)
        with self._lock:
            if key in self.seen:
                return True
            self.seen[key] = time.time()
            if len(self.seen) > 2000:
                now = time.time()
                self.seen = {k:v for k,v in self.seen.items() if now - v < 60}
            return False

    def close(self):
        self.sock.close()

    def _enqueue_buffer(self, data, addr):
        with self._buffer_lock:
            self._buffer.append((data, addr))

    def _dequeue_buffer(self):
        with self._buffer_lock:
            if self._buffer:
                return self._buffer.popleft()
        return None
