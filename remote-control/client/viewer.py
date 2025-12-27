"""
Cliente visor para el escritorio remoto (Fase 1 - MVP local).

Responsabilidades:
- Conectarse al host por TCP.
- Recibir frames de pantalla y mostrarlos en una ventana usando OpenCV.
- Capturar eventos de ratón/teclado sobre la ventana y enviarlos al host.
- Manejar reconexión básica si se pierde la conexión.

NOTA: Este módulo usa OpenCV en lugar de Tkinter para evitar crashes
en macOS con OpenCore y GPU AMD FirePro.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np
from PIL import Image
from pynput import keyboard as pynput_keyboard

from utils import net, crypto


DEFAULT_PORT = 5000


@dataclass
class ClientConfig:
    host: str
    port: int = DEFAULT_PORT
    reconnect_delay: float = 3.0
    encryption_key: Optional[bytes] = None


class RemoteViewerApp:
    """
    Aplicación que muestra los frames recibidos del host usando OpenCV
    y captura eventos de entrada para enviarlos de vuelta.
    """

    def __init__(self, config: ClientConfig) -> None:
        self.config = config
        self.sock = None
        self.running = True
        self.current_frame: Optional[np.ndarray] = None
        self.frame_lock = threading.Lock()
        
        # Resolución de pantalla del host (se actualiza con cada frame)
        self.host_screen_width = 1920  # valores por defecto
        self.host_screen_height = 1080
        self.resolution_lock = threading.Lock()
        
        # Estado para eventos de mouse/teclado
        self.mouse_x = 0
        self.mouse_y = 0
        self.mouse_pressed = False
        
        # Nombre de la ventana OpenCV
        self.window_name = "Remote Desktop Viewer (MVP) - Presiona 'q' para salir"
        cv2.namedWindow(self.window_name, cv2.WINDOW_NORMAL)
        
        # Configurar callback de mouse (OpenCV requiere esto para eventos de mouse)
        cv2.setMouseCallback(self.window_name, self._on_mouse_event)
        
        # Listener de teclado global usando pynput
        self.keyboard_listener: Optional[pynput_keyboard.Listener] = None
        self._setup_keyboard_listener()
        
        # Hilo de red para recibir frames
        self.network_thread = threading.Thread(target=self._network_loop, daemon=True)
        self.network_thread.start()

    # ----------------- gestión de red -----------------
    def _connect(self) -> bool:
        """
        Intenta conectar al host. Retorna True si la conexión fue exitosa.
        """
        from utils import net as net_mod
        
        while self.running:
            try:
                print(f"[CLIENT] Conectando a {self.config.host}:{self.config.port}...")
                self.sock = net_mod.create_client_socket(self.config.host, self.config.port)
                print("[CLIENT] Conectado.")
                return True
            except Exception as exc:
                if not self.running:
                    return False
                print(f"[CLIENT] Error de conexión: {exc}. Reintentando en {self.config.reconnect_delay}s...")
                time.sleep(self.config.reconnect_delay)
        return False

    def _network_loop(self) -> None:
        """
        Bucle principal de recepción de frames.
        Reintenta la conexión si se pierde.
        """
        while self.running:
            if not self._connect():
                break
            
            if not self.sock:
                break
                
            try:
                while self.running:
                    # Recibir datos del socket
                    data = net.recv_with_length(self.sock)
                    if data is None:
                        raise ConnectionError("Conexión cerrada por el host")
                    
                    # Descifrar si es necesario
                    decrypted = crypto.maybe_decrypt(data, self.config.encryption_key)
                    
                    # Parsear el mensaje: primeros 2 bytes = longitud del header JSON
                    if len(decrypted) < 2:
                        continue
                    
                    header_len = int.from_bytes(decrypted[:2], "big")
                    if len(decrypted) < 2 + header_len:
                        continue
                    
                    header_bytes = decrypted[2 : 2 + header_len]
                    frame_bytes = decrypted[2 + header_len :]
                    
                    try:
                        header = json.loads(header_bytes.decode("utf-8"))
                    except json.JSONDecodeError:
                        continue
                    
                    if header.get("type") != "frame":
                        continue
                    
                    # Actualizar resolución de pantalla del host si está disponible
                    screen_width = header.get("screen_width")
                    screen_height = header.get("screen_height")
                    if screen_width and screen_height:
                        with self.resolution_lock:
                            self.host_screen_width = int(screen_width)
                            self.host_screen_height = int(screen_height)
                    
                    # Convertir JPEG bytes a PIL Image
                    img = net.jpeg_bytes_to_image(frame_bytes)
                    
                    # Convertir PIL Image (RGB) a numpy array (BGR para OpenCV)
                    frame_array = np.array(img)
                    frame_bgr = cv2.cvtColor(frame_array, cv2.COLOR_RGB2BGR)
                    
                    # Actualizar el frame actual (thread-safe)
                    with self.frame_lock:
                        self.current_frame = frame_bgr
                        
            except Exception as exc:
                if self.running:
                    print(f"[CLIENT] Error en bucle de red: {exc}")
                    print("[CLIENT] Conexión perdida. Reintentando...")
                try:
                    if self.sock:
                        self.sock.close()
                except Exception:
                    pass
                self.sock = None
                if self.running:
                    time.sleep(self.config.reconnect_delay)

    # ----------------- actualización de UI -----------------
    def _update_display(self) -> None:
        """
        Actualiza la ventana OpenCV con el frame actual.
        Debe ejecutarse en el hilo principal.
        """
        with self.frame_lock:
            if self.current_frame is not None:
                cv2.imshow(self.window_name, self.current_frame)
            else:
                # Mostrar mensaje de "Conectando..." cuando no hay frame
                blank = np.zeros((480, 640, 3), dtype=np.uint8)
                cv2.putText(
                    blank,
                    "Conectando al host...",
                    (150, 240),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1,
                    (255, 255, 255),
                    2,
                )
                cv2.imshow(self.window_name, blank)

    # ----------------- envío de eventos de entrada -----------------
    def _send_event(self, event_dict: dict) -> None:
        """
        Envía un evento de entrada al host.
        Thread-safe: puede ser llamado desde cualquier hilo.
        """
        if not self.sock:
            return
        try:
            payload = json.dumps(event_dict).encode("utf-8")
            encrypted = crypto.maybe_encrypt(payload, self.config.encryption_key)
            net.send_with_length(self.sock, encrypted)
        except Exception:
            # En MVP ignoramos errores; el bucle de red se encargará de reconectar
            pass

    # ----------------- mapeo de coordenadas -----------------
    def _map_coordinates(self, window_x: int, window_y: int) -> tuple[int, int]:
        """
        Mapea coordenadas de la ventana OpenCV a la resolución real del host.
        
        Args:
            window_x: Coordenada X en la ventana OpenCV
            window_y: Coordenada Y en la ventana OpenCV
        
        Returns:
            Tupla (host_x, host_y) con las coordenadas mapeadas
        """
        with self.frame_lock:
            if self.current_frame is None:
                return (window_x, window_y)
            
            # Obtener dimensiones del frame actual
            frame_height, frame_width = self.current_frame.shape[:2]
        
        with self.resolution_lock:
            host_width = self.host_screen_width
            host_height = self.host_screen_height
        
        # Obtener dimensiones de la ventana OpenCV
        # Nota: cv2.getWindowImageRect no está disponible en todas las versiones,
        # así que usamos el tamaño del frame como referencia
        # Si la ventana está redimensionada, OpenCV escala el frame automáticamente,
        # pero las coordenadas del mouse son relativas al frame original
        
        # Calcular escala
        scale_x = host_width / frame_width if frame_width > 0 else 1.0
        scale_y = host_height / frame_height if frame_height > 0 else 1.0
        
        # Mapear coordenadas
        host_x = int(window_x * scale_x)
        host_y = int(window_y * scale_y)
        
        # Asegurar que estén dentro de los límites
        host_x = max(0, min(host_x, host_width - 1))
        host_y = max(0, min(host_y, host_height - 1))
        
        return (host_x, host_y)

    # ----------------- eventos de mouse (OpenCV callback) -----------------
    def _on_mouse_event(self, event: int, x: int, y: int, flags: int, param) -> None:
        """
        Callback de OpenCV para eventos de mouse.
        
        OpenCV eventos:
        - cv2.EVENT_MOUSEMOVE: movimiento del mouse
        - cv2.EVENT_LBUTTONDOWN: botón izquierdo presionado
        - cv2.EVENT_LBUTTONUP: botón izquierdo liberado
        - cv2.EVENT_RBUTTONDOWN: botón derecho presionado
        - cv2.EVENT_RBUTTONUP: botón derecho liberado
        - cv2.EVENT_MBUTTONDOWN: botón medio presionado
        - cv2.EVENT_MBUTTONUP: botón medio liberado
        - cv2.EVENT_MOUSEWHEEL: scroll del mouse (flags contiene la dirección)
        """
        # Mapear coordenadas a la resolución del host
        host_x, host_y = self._map_coordinates(x, y)
        
        self.mouse_x = x
        self.mouse_y = y
        
        if event == cv2.EVENT_MOUSEMOVE:
            # Enviar movimiento del mouse
            ev = {
                "type": "mouse_move",
                "x": host_x,
                "y": host_y,
            }
            self._send_event(ev)
            
        elif event == cv2.EVENT_LBUTTONDOWN:
            self.mouse_pressed = True
            ev = {
                "type": "mouse_click",
                "x": host_x,
                "y": host_y,
                "button": "left",
                "pressed": True,
            }
            self._send_event(ev)
            
        elif event == cv2.EVENT_LBUTTONUP:
            self.mouse_pressed = False
            ev = {
                "type": "mouse_click",
                "x": host_x,
                "y": host_y,
                "button": "left",
                "pressed": False,
            }
            self._send_event(ev)
            
        elif event == cv2.EVENT_RBUTTONDOWN:
            ev = {
                "type": "mouse_click",
                "x": host_x,
                "y": host_y,
                "button": "right",
                "pressed": True,
            }
            self._send_event(ev)
            
        elif event == cv2.EVENT_RBUTTONUP:
            ev = {
                "type": "mouse_click",
                "x": host_x,
                "y": host_y,
                "button": "right",
                "pressed": False,
            }
            self._send_event(ev)
            
        elif event == cv2.EVENT_MBUTTONDOWN:
            ev = {
                "type": "mouse_click",
                "x": host_x,
                "y": host_y,
                "button": "middle",
                "pressed": True,
            }
            self._send_event(ev)
            
        elif event == cv2.EVENT_MBUTTONUP:
            ev = {
                "type": "mouse_click",
                "x": host_x,
                "y": host_y,
                "button": "middle",
                "pressed": False,
            }
            self._send_event(ev)
        
        # Manejar scroll del mouse
        # En OpenCV, el scroll puede detectarse de varias formas según la plataforma
        # 1. cv2.EVENT_MOUSEWHEEL (Windows/Linux)
        # 2. Flags en eventos de movimiento (macOS puede usar esto)
        # 3. Detección mediante flags en cualquier evento
        
        # Detectar scroll vertical
        if event == cv2.EVENT_MOUSEWHEEL:
            # Windows/Linux: flags contiene el delta del scroll
            # flags > 0 = scroll arriba, flags < 0 = scroll abajo
            scroll_delta = flags
            if scroll_delta > 0:
                dy = 3  # scroll hacia arriba
            else:
                dy = -3  # scroll hacia abajo
            
            ev = {
                "type": "mouse_scroll",
                "x": host_x,
                "y": host_y,
                "dx": 0,  # scroll horizontal (no soportado en esta versión)
                "dy": dy,
            }
            self._send_event(ev)
        
        # Detectar scroll usando flags (alternativa para macOS)
        # cv2.EVENT_FLAG_CTRLKEY + movimiento puede indicar scroll en algunos sistemas
        # También podemos detectar scroll mediante el botón medio + movimiento
        elif flags & cv2.EVENT_FLAG_CTRLKEY and event == cv2.EVENT_MOUSEMOVE:
            # En macOS, a veces el scroll se detecta como movimiento con Ctrl
            # Esto es una heurística y puede necesitar ajustes
            pass  # Por ahora no implementamos esta detección alternativa

    # ----------------- eventos de teclado -----------------
    def _setup_keyboard_listener(self) -> None:
        """
        Configura el listener de teclado global usando pynput.
        
        NOTA: pynput captura eventos de teclado a nivel global del sistema.
        Esto significa que capturará todas las teclas presionadas, incluso si
        la ventana OpenCV no tiene el foco. Para un control remoto esto puede
        ser útil, pero el usuario debe tener cuidado de no escribir en otras
        aplicaciones mientras el cliente está activo.
        """
        def on_press(key):
            """Callback cuando se presiona una tecla."""
            if not self.running:
                return False
            
            # Detectar 'q' para salir (solo si es un carácter simple)
            try:
                if hasattr(key, 'char') and key.char == 'q':
                    # Detener la aplicación
                    self.running = False
                    return False
            except AttributeError:
                pass
            
            # Enviar evento al host
            self._send_key_event(key, True)
            return True
        
        def on_release(key):
            """Callback cuando se libera una tecla."""
            if not self.running:
                return False
            self._send_key_event(key, False)
            return True
        
        # Crear listener en un hilo separado
        self.keyboard_listener = pynput_keyboard.Listener(
            on_press=on_press,
            on_release=on_release
        )
        self.keyboard_listener.start()

    def _send_key_event(self, key, pressed: bool) -> None:
        """
        Envía un evento de teclado al host.
        
        Args:
            key: Objeto Key de pynput o carácter
            pressed: True si se presionó, False si se liberó
        """
        try:
            key_str = self._key_to_string(key)
            if key_str is None:
                return
            
            ev = {
                "type": "key_press" if pressed else "key_release",
                "key": key_str,
            }
            self._send_event(ev)
        except Exception:
            pass  # Ignorar errores de teclas inválidas

    def _key_to_string(self, key) -> Optional[str]:
        """
        Convierte un objeto Key de pynput a una representación string.
        
        Retorna None si la tecla no es válida o no debe enviarse.
        """
        try:
            # Si es una tecla especial (Key.ctrl, Key.alt, etc.)
            if hasattr(key, 'name'):
                # Teclas especiales tienen un atributo 'name'
                return f"Key.{key.name}"
            
            # Si es un carácter simple
            if hasattr(key, 'char') and key.char is not None:
                return key.char
            
            # Intentar obtener el nombre de la tecla
            if hasattr(key, '__str__'):
                key_str = str(key)
                # pynput puede retornar cosas como "'a'" o "Key.ctrl"
                if key_str.startswith("'") and key_str.endswith("'"):
                    return key_str[1:-1]  # Remover comillas
                return key_str
            
            return None
        except Exception:
            return None

    def _handle_keyboard_input(self, key_code: int) -> bool:
        """
        Maneja la entrada de teclado desde OpenCV (solo para detectar 'q' para salir).
        
        Retorna True si se debe continuar, False si se debe salir (tecla 'q').
        
        NOTA: La captura principal de teclado se hace con pynput en _setup_keyboard_listener.
        Este método solo se usa para detectar 'q' en cv2.waitKey como fallback.
        """
        if key_code == ord('q') or key_code == ord('Q'):
            return False
        return True

    # ----------------- ciclo de vida -----------------
    def run(self) -> None:
        """
        Bucle principal de la aplicación OpenCV.
        Actualiza la ventana y maneja eventos hasta que se presiona 'q'.
        """
        try:
            while self.running:
                # Actualizar la ventana con el frame actual
                self._update_display()
                
                # Esperar 1ms y verificar teclas presionadas
                # waitKey retorna -1 si no hay tecla presionada
                key = cv2.waitKey(1) & 0xFF
                
                if key != 255:  # 255 = -1 en uint8
                    if not self._handle_keyboard_input(key):
                        break
                
                # Pequeña pausa para no saturar la CPU
                time.sleep(0.01)
                
        except KeyboardInterrupt:
            print("\n[CLIENT] Interrumpido por el usuario.")
        finally:
            self.stop()

    def stop(self) -> None:
        """
        Detiene la aplicación y cierra recursos.
        """
        self.running = False
        
        # Detener listener de teclado
        if self.keyboard_listener is not None:
            try:
                self.keyboard_listener.stop()
            except Exception:
                pass
        
        # Cerrar socket
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        
        # Cerrar ventana OpenCV
        cv2.destroyAllWindows()
        print("[CLIENT] Aplicación cerrada.")


def parse_args() -> ClientConfig:
    parser = argparse.ArgumentParser(
        description="Cliente visor de escritorio remoto (MVP local) - Usa OpenCV."
    )
    parser.add_argument("host", help="Dirección IP del host al que conectar.")
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="Puerto TCP del host."
    )
    parser.add_argument(
        "--key",
        type=str,
        default="",
        help="Clave opcional para XOR (no segura, placeholder para futuras fases).",
    )
    parser.add_argument(
        "--reconnect-delay",
        type=float,
        default=3.0,
        help="Segundos a esperar antes de reintentar la conexión.",
    )
    args = parser.parse_args()
    key_bytes = args.key.encode("utf-8") if args.key else None
    return ClientConfig(
        host=args.host,
        port=args.port,
        reconnect_delay=args.reconnect_delay,
        encryption_key=key_bytes,
    )


def main() -> None:
    config = parse_args()
    app = RemoteViewerApp(config)
    app.run()


if __name__ == "__main__":
    main()
