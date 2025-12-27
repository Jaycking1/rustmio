"""
Alias del módulo de cifrado principal ubicado en `utils.crypto`.

Se mantiene este archivo para compatibilidad con el diseño propuesto
(`server/crypto.py`), pero la lógica real vive en `utils.crypto`.
"""

from utils.crypto import *  # noqa: F401,F403



