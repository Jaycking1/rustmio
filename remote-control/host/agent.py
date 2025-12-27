"""
Agente del host para el escritorio remoto (Fase 1 - MVP local).

Responsabilidades:
- Capturar la pantalla periódicamente usando `mss`.
+- Convertir los frames a JPEG usando Pillow.
- Enviar los frames al cliente por TCP.
- Recibir eventos de ratón/teclado del cliente y ejecutarlos con `pynput`.

Este módulo no implementa todavía cifrado fuerte ni servidor de
coordinación. La conexión es directa host<->cliente en la misma LAN
o mediante IP pública conocida.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from dataclasses import dataclass
from typing import Optional

import mss
from PIL import Image
from pynput import mouse as pynput_mouse
from pynput import keyboard as pynput_keyboard

from utils import net, crypto


DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 5000
DEFAULT_FPS = 10  # frames por segundo


@dataclass
class HostConfig:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    fps: int = DEFAULT_FPS
    encryption_key: Optional[bytes] = None  # para futuras fases


class InputExecutor:
    """
    Ejecuta eventos de ratón y teclado recibidos desde el cliente.

    El formato de evento es un dict JSON con campos:
    - type: "mouse_move" | "mouse_click" | "mouse_scroll" | "key_press" | "key_release"
    - x, y, button, pressed, key, dx, dy, etc. según el tipo.
    """

    def __init__(self) -> None:
        self.mouse_controller = pynput_mouse.Controller()
        self.keyboard_controller = pynput_keyboard.Controller()

    def handle_event(self, event: dict) -> None:
        """
        Maneja un evento recibido del cliente.
        Ignora eventos inválidos sin crashear.
        """
        try:
            etype = event.get("type")
            if etype == "mouse_move":
                self._handle_mouse_move(event)
            elif etype == "mouse_click":
                self._handle_mouse_click(event)
            elif etype == "mouse_scroll":
                self._handle_mouse_scroll(event)
            elif etype == "key_press":
                self._handle_key_press(event)
            elif etype == "key_release":
                self._handle_key_release(event)
        except Exception as exc:
            # Ignorar errores para evitar crashes, pero loguear para debugging
            print(f"[HOST] Error al ejecutar evento {event.get('type', 'unknown')}: {exc}")

    # ----------------- ratón -----------------
    def _handle_mouse_move(self, event: dict) -> None:
        """Mueve el mouse a las coordenadas especificadas."""
        x = event.get("x")
        y = event.get("y")
        if x is not None and y is not None:
            try:
                # Validar que las coordenadas sean números válidos
                x = int(float(x))
                y = int(float(y))
                # pynput acepta coordenadas negativas o fuera de pantalla, pero las validamos
                if x >= 0 and y >= 0:
                    self.mouse_controller.position = (x, y)
            except (ValueError, TypeError, OverflowError):
                pass  # Ignorar coordenadas inválidas

    def _handle_mouse_click(self, event: dict) -> None:
        """Maneja clicks del mouse (izquierdo, derecho, medio)."""
        x = event.get("x")
        y = event.get("y")
        button_name = event.get("button", "left")
        pressed = event.get("pressed", True)

        button = {
            "left": pynput_mouse.Button.left,
            "right": pynput_mouse.Button.right,
            "middle": pynput_mouse.Button.middle,
        }.get(button_name, pynput_mouse.Button.left)

        try:
            if x is not None and y is not None:
                x = int(float(x))
                y = int(float(y))
                if x >= 0 and y >= 0:
                    self.mouse_controller.position = (x, y)
            
            if pressed:
                self.mouse_controller.press(button)
            else:
                self.mouse_controller.release(button)
        except (ValueError, TypeError, OverflowError):
            pass  # Ignorar eventos inválidos

    def _handle_mouse_scroll(self, event: dict) -> None:
        """Maneja el scroll del mouse."""
        x = event.get("x")
        y = event.get("y")
        dx = event.get("dx", 0)  # scroll horizontal
        dy = event.get("dy", 0)  # scroll vertical

        try:
            # Mover el mouse a la posición si se especifica
            if x is not None and y is not None:
                x = int(float(x))
                y = int(float(y))
                if x >= 0 and y >= 0:
                    self.mouse_controller.position = (x, y)
            
            # Ejecutar scroll
            # pynput espera (x, y) donde x es horizontal, y es vertical
            dx = float(dx)
            dy = float(dy)
            if dx != 0 or dy != 0:
                self.mouse_controller.scroll(dx, dy)
        except (ValueError, TypeError, OverflowError):
            pass  # Ignorar eventos inválidos

    # ----------------- teclado -----------------
    def _handle_key_press(self, event: dict) -> None:
        """Presiona una tecla."""
        key = event.get("key")
        if key is None:
            return
        try:
            parsed_key = self._parse_key(key)
            if parsed_key is not None:
                self.keyboard_controller.press(parsed_key)
        except Exception:
            pass  # Ignorar errores de teclas inválidas

    def _handle_key_release(self, event: dict) -> None:
        """Libera una tecla."""
        key = event.get("key")
        if key is None:
            return
        try:
            parsed_key = self._parse_key(key)
            if parsed_key is not None:
                self.keyboard_controller.release(parsed_key)
        except Exception:
            pass  # Ignorar errores de teclas inválidas

    def _parse_key(self, key):
        """
        Convierte una representación de tecla en el objeto de pynput correspondiente.
        
        Soporta:
        - Caracteres simples: 'a', 'b', '1', '2', etc.
        - Teclas especiales: 'ctrl', 'alt', 'shift', 'enter', 'space', etc.
        - Representación como string de Key: "Key.ctrl", "Key.alt_l", etc.
        
        Retorna None si la tecla no es válida.
        """
        if not key or not isinstance(key, str):
            return None
        
        # Si es un carácter simple (1 carácter), retornarlo directamente
        if len(key) == 1:
            return key
        
        # Si empieza con "Key.", intentar obtener el atributo de pynput.keyboard.Key
        if key.startswith("Key."):
            key_name = key[4:]  # Remover "Key."
            try:
                return getattr(pynput_keyboard.Key, key_name)
            except AttributeError:
                return None
        
        # Mapeo de nombres comunes a objetos Key de pynput
        key_mapping = {
            "ctrl": pynput_keyboard.Key.ctrl,
            "ctrl_l": pynput_keyboard.Key.ctrl_l,
            "ctrl_r": pynput_keyboard.Key.ctrl_r,
            "alt": pynput_keyboard.Key.alt,
            "alt_l": pynput_keyboard.Key.alt_l,
            "alt_r": pynput_keyboard.Key.alt_r,
            "alt_gr": pynput_keyboard.Key.alt_gr,
            "shift": pynput_keyboard.Key.shift,
            "shift_l": pynput_keyboard.Key.shift_l,
            "shift_r": pynput_keyboard.Key.shift_r,
            "cmd": pynput_keyboard.Key.cmd,  # Command en macOS
            "cmd_l": pynput_keyboard.Key.cmd_l,
            "cmd_r": pynput_keyboard.Key.cmd_r,
            "enter": pynput_keyboard.Key.enter,
            "return": pynput_keyboard.Key.enter,
            "space": pynput_keyboard.Key.space,
            "tab": pynput_keyboard.Key.tab,
            "backspace": pynput_keyboard.Key.backspace,
            "delete": pynput_keyboard.Key.delete,
            "esc": pynput_keyboard.Key.esc,
            "escape": pynput_keyboard.Key.esc,
            "up": pynput_keyboard.Key.up,
            "down": pynput_keyboard.Key.down,
            "left": pynput_keyboard.Key.left,
            "right": pynput_keyboard.Key.right,
            "home": pynput_keyboard.Key.home,
            "end": pynput_keyboard.Key.end,
            "page_up": pynput_keyboard.Key.page_up,
            "page_down": pynput_keyboard.Key.page_down,
            "insert": pynput_keyboard.Key.insert,
            "f1": pynput_keyboard.Key.f1,
            "f2": pynput_keyboard.Key.f2,
            "f3": pynput_keyboard.Key.f3,
            "f4": pynput_keyboard.Key.f4,
            "f5": pynput_keyboard.Key.f5,
            "f6": pynput_keyboard.Key.f6,
            "f7": pynput_keyboard.Key.f7,
            "f8": pynput_keyboard.Key.f8,
            "f9": pynput_keyboard.Key.f9,
            "f10": pynput_keyboard.Key.f10,
            "f11": pynput_keyboard.Key.f11,
            "f12": pynput_keyboard.Key.f12,
        }
        
        key_lower = key.lower()
        if key_lower in key_mapping:
            return key_mapping[key_lower]
        
        # Intentar obtener directamente como atributo de Key
        try:
            return getattr(pynput_keyboard.Key, key_lower)
        except AttributeError:
            # Si no es una tecla especial reconocida, retornar None
            return None


class ScreenStreamer:
    """
    Captura la pantalla y envía frames al cliente de forma continua.
    """

    def __init__(self, sock, config: HostConfig) -> None:
        self.sock = sock
        self.config = config
        self._stop_event = threading.Event()

    def start(self) -> None:
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _run(self) -> None:
        with mss.mss() as sct:
            monitor = sct.monitors[1]  # pantalla principal
            delay = 1.0 / max(self.config.fps, 1)
            
            # Obtener resolución de pantalla una vez
            screen_width = monitor["width"]
            screen_height = monitor["height"]
            
            while not self._stop_event.is_set():
                start_time = time.time()
                sct_img = sct.grab(monitor)
                img = Image.frombytes("RGB", sct_img.size, sct_img.rgb)

                jpeg_bytes = net.image_to_jpeg_bytes(img, quality=50)

                # Empaquetamos en un mensaje JSON+binario simple:
                # tipo "frame" + resolución de pantalla + datos JPEG
                message = {
                    "type": "frame",
                    "timestamp": time.time(),
                    "screen_width": screen_width,
                    "screen_height": screen_height,
                }
                header_bytes = json.dumps(message).encode("utf-8")

                payload = len(header_bytes).to_bytes(2, "big") + header_bytes + jpeg_bytes
                encrypted_payload = crypto.maybe_encrypt(payload, self.config.encryption_key)
                try:
                    net.send_with_length(self.sock, encrypted_payload)
                except Exception:
                    break

                elapsed = time.time() - start_time
                remaining = delay - elapsed
                if remaining > 0:
                    time.sleep(remaining)


def _input_listener_loop(sock, config: HostConfig, executor: InputExecutor) -> None:
    """
    Bucle que recibe eventos de entrada del cliente y los ejecuta.
    """
    while True:
        try:
            data = net.recv_with_length(sock)
            if data is None:
                break
            decrypted = crypto.maybe_decrypt(data, config.encryption_key)
            try:
                event = json.loads(decrypted.decode("utf-8"))
            except json.JSONDecodeError:
                continue
            executor.handle_event(event)
        except Exception:
            break


def run_host(config: HostConfig) -> None:
    """
    Punto de entrada principal para el host.
    """
    print(f"[HOST] Escuchando en {config.host}:{config.port}")
    server_sock = net.create_server_socket(config.host, config.port)
    try:
        conn, addr = server_sock.accept()
        print(f"[HOST] Cliente conectado desde {addr}")

        streamer = ScreenStreamer(conn, config)
        executor = InputExecutor()

        # Hilo para eventos de entrada
        input_thread = threading.Thread(
            target=_input_listener_loop, args=(conn, config, executor), daemon=True
        )
        input_thread.start()

        # Hilo para envío de frames
        streamer.start()

        # Mantener el hilo principal vivo mientras haya conexión
        try:
            while input_thread.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            print("[HOST] Interrumpido por el usuario.")
        finally:
            streamer.stop()
    finally:
        server_sock.close()


def parse_args() -> HostConfig:
    parser = argparse.ArgumentParser(description="Agente host de escritorio remoto (MVP local).")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Dirección IP en la que escuchar.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Puerto TCP para la conexión.")
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Frames por segundo a capturar.")
    parser.add_argument(
        "--key",
        type=str,
        default="",
        help="Clave opcional para XOR (no segura, placeholder para futuras fases).",
    )
    args = parser.parse_args()
    key_bytes = args.key.encode("utf-8") if args.key else None
    return HostConfig(host=args.host, port=args.port, fps=args.fps, encryption_key=key_bytes)


def main() -> None:
    config = parse_args()
    run_host(config)


if __name__ == "__main__":
    main()


