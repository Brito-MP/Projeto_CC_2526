import socket
import sys
import threading
from pathlib import Path
from telemetry_format import decode_telemetry, TOTAL_SIZE

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
try:
    from ObservationAPI import data_store
except Exception:
    data_store = None

HOST = "0.0.0.0"
PORT = 9090


def recv_exact(conn, size):
    """Garantir que recebemos exatamente 'size' bytes."""
    data = b""
    while len(data) < size:
        packet = conn.recv(size - len(data))
        if not packet:
            return None
        data += packet
    return data


def handle_client(conn, addr):
    #print(f"[Conexão estabelecida] {addr}")

    try:
        while True:
            msg = recv_exact(conn, TOTAL_SIZE)
            if not msg:
                break

            telemetry = decode_telemetry(msg)
            # Format timestamp HHMM → HH:MM for readability
            ts_raw = int(telemetry.get("timestamp", 0))
            hh = ts_raw // 100
            mm = ts_raw % 100
            telemetry["timestamp_hhmm"] = f"{hh:02d}:{mm:02d}"

            print(f"\n\n[TELEMETRIA RECEBIDA DE ROVER {telemetry['rover_id']}]")
            print(telemetry)

            # Persistir no data store da API de observação (se disponível)
            if data_store:
                data_store.record_telemetry(telemetry)

            # ACK também binário (1 byte: 0xAA)
            conn.sendall(b"\xAA")

    except Exception as e:
        print(f"[Erro com {addr}] {e}")

    finally:
        conn.close()
        #print(f"[Conexão encerrada] {addr}")


def start_server():
    print(f"[SERVIDOR] Nave-Mãe em {HOST}:{PORT}")
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(5)

    while True:
        conn, addr = server.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    start_server()
