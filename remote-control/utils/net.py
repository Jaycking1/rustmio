"""
Utilidades de red para el proyecto de escritorio remoto.

Proporciona funciones para:
- Crear sockets TCP de servidor y cliente.
- Enviar y recibir mensajes con un encabezado de longitud fijo.
- Serializar y deserializar frames de imagen.

En esta fase (MVP local) la comunicación NO está cifrada. El cifrado
se añadirá utilizando el módulo `crypto` en una fase posterior.
"""

from __future__ import annotations

import socket
import struct
from typing import Tuple, Optional

from PIL import Image
import io


DEFAULT_BUFFER_SIZE = 65536  # 64 KiB


def create_server_socket(host: str, port: int, backlog: int = 1) -> socket.socket:
    """
    Crea un socket de servidor TCP ligado a (host, port).

    No hace accept(); el llamador debe encargarse.
    """
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(backlog)
    return srv


def create_client_socket(host: str, port: int, timeout: Optional[float] = 10.0) -> socket.socket:
    """
    Crea un socket de cliente TCP conectado a (host, port).
    """
    cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if timeout is not None:
        cli.settimeout(timeout)
    cli.connect((host, port))
    # una vez conectado, podemos volver a modo bloqueante estándar
    cli.settimeout(None)
    return cli


def send_with_length(sock: socket.socket, payload: bytes) -> None:
    """
    Envía un mensaje precedido por un encabezado de longitud de 4 bytes (big endian).
    """
    header = struct.pack("!I", len(payload))
    _send_all(sock, header + payload)


def recv_with_length(sock: socket.socket) -> Optional[bytes]:
    """
    Recibe un mensaje que está prefijado con un entero de 4 bytes (big endian)
    que indica la longitud del payload.

    Devuelve None si el socket se cierra de forma limpia antes de recibir datos.
    """
    header = _recv_exact(sock, 4)
    if not header:
        return None
    (length,) = struct.unpack("!I", header)
    if length == 0:
        return b""
    return _recv_exact(sock, length)


def _send_all(sock: socket.socket, data: bytes) -> None:
    """
    Envía todos los bytes del buffer manejando envíos parciales.
    """
    view = memoryview(data)
    total_sent = 0
    while total_sent < len(data):
        sent = sock.send(view[total_sent:])
        if sent == 0:
            raise ConnectionError("Conexión cerrada durante el envío de datos")
        total_sent += sent


def _recv_exact(sock: socket.socket, num_bytes: int) -> Optional[bytes]:
    """
    Lee exactamente num_bytes del socket, o None si se cierra antes de tiempo.
    """
    chunks = []
    bytes_recd = 0
    while bytes_recd < num_bytes:
        chunk = sock.recv(min(num_bytes - bytes_recd, DEFAULT_BUFFER_SIZE))
        if chunk == b"":
            # socket cerrado
            if bytes_recd == 0:
                return None
            raise ConnectionError("Conexión cerrada inesperadamente durante la recepción")
        chunks.append(chunk)
        bytes_recd += len(chunk)
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# Serialización de frames de imagen (JPEG)
# ---------------------------------------------------------------------------

def image_to_jpeg_bytes(image: Image.Image, quality: int = 50) -> bytes:
    """
    Convierte un objeto PIL.Image en bytes JPEG comprimidos.

    quality: 1-95 (50 es un buen compromiso para un MVP).
    """
    buffer = io.BytesIO()
    # optimizar para velocidad sobre calidad de color perfecta
    image = image.convert("RGB")
    image.save(buffer, format="JPEG", quality=quality, optimize=False)
    return buffer.getvalue()


def jpeg_bytes_to_image(data: bytes) -> Image.Image:
    """
    Reconstruye un objeto PIL.Image desde bytes JPEG.
    """
    buffer = io.BytesIO(data)
    return Image.open(buffer).convert("RGB")




