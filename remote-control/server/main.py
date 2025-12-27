"""
Servidor de coordinación (esqueleto) para futuras fases.

En el MVP local no es estrictamente necesario: cliente y host se conectan
directamente mediante IP. Este archivo deja preparada la estructura
para registrar hosts y que los clientes consulten la IP correspondiente.
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
from typing import Dict, Tuple


DEFAULT_PORT = 6000


class CoordinationServer:
    """
    Servidor muy simple que mantiene un mapa {host_id: (ip, port)} en memoria.

    Protocolo de texto (JSON por línea) muy sencillo:
    - Registro de host:
        {"action": "register", "host_id": "mi-host", "port": 5000}
    - Consulta de cliente:
        {"action": "lookup", "host_id": "mi-host"}
    """

    def __init__(self, host: str = "0.0.0.0", port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self._registry: Dict[str, Tuple[str, int]] = {}

    def start(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(5)
        print(f"[SERVER] Coordinación escuchando en {self.host}:{self.port}")

        try:
            while True:
                conn, addr = srv.accept()
                threading.Thread(target=self._handle_client, args=(conn, addr), daemon=True).start()
        finally:
            srv.close()

    def _handle_client(self, conn: socket.socket, addr):
        try:
            data = conn.recv(4096)
            if not data:
                return
            try:
                req = json.loads(data.decode("utf-8"))
            except json.JSONDecodeError:
                return

            action = req.get("action")
            if action == "register":
                host_id = req.get("host_id")
                port = int(req.get("port", 0))
                if host_id and port:
                    self._registry[host_id] = (addr[0], port)
                    resp = {"status": "ok"}
                else:
                    resp = {"status": "error", "message": "host_id o port inválidos"}
            elif action == "lookup":
                host_id = req.get("host_id")
                info = self._registry.get(host_id)
                if info:
                    resp = {"status": "ok", "ip": info[0], "port": info[1]}
                else:
                    resp = {"status": "not_found"}
            else:
                resp = {"status": "error", "message": "acción desconocida"}

            conn.sendall(json.dumps(resp).encode("utf-8"))
        finally:
            conn.close()


def parse_args():
    parser = argparse.ArgumentParser(description="Servidor de coordinación para escritorio remoto.")
    parser.add_argument("--host", default="0.0.0.0", help="IP de escucha.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Puerto de escucha.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    server = CoordinationServer(host=args.host, port=args.port)
    server.start()


if __name__ == "__main__":
    main()


