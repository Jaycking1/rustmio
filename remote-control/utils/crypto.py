"""
Módulo de cifrado para el proyecto de escritorio remoto.

En la Fase 1 (MVP local) solo implementamos un "cifrado" muy básico
tipo XOR opcional, principalmente como esqueleto para integrar
en la Fase 2/3 un cifrado real (AES/TLS).

IMPORTANTE: El XOR que se implementa aquí NO es seguro y solo
se utiliza como placeholder. Para entornos reales deberá
reemplazarse por AES (por ejemplo con la librería `cryptography`)
o por sockets TLS (`ssl`).
"""

from __future__ import annotations

from typing import Optional


def xor_encrypt(data: bytes, key: bytes) -> bytes:
    """
    Cifra/descifra datos usando XOR con una clave.

    Esta operación es simétrica: encrypt(encrypt(data, key), key) == data
    y sirve aquí únicamente para demostrar cómo integrar una capa de
    transformación de datos en el flujo de red.
    """
    if not key:
        return data
    key_len = len(key)
    return bytes(b ^ key[i % key_len] for i, b in enumerate(data))


def maybe_encrypt(data: bytes, key: Optional[bytes]) -> bytes:
    """
    Aplica cifrado XOR si se proporciona clave, o devuelve los datos tal cual.
    """
    if key is None:
        return data
    return xor_encrypt(data, key)


def maybe_decrypt(data: bytes, key: Optional[bytes]) -> bytes:
    """
    El XOR es simétrico, así que reutilizamos la misma función.
    """
    if key is None:
        return data
    return xor_encrypt(data, key)




