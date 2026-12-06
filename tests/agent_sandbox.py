"""Intérprete de los tests dentro de Landlock.

En el contenedor `executor`, `python3` está en /usr/local, dentro de `SYSTEM_READ_ONLY`. En CI
y en desarrollo puede estar en otro prefijo (por ejemplo, /opt/hostedtoolcache o un venv). Los
tests lo declaran de forma explícita, igual que tendría que hacerlo un despliegue no estándar,
en lugar de ampliar la política por defecto.
"""

import os
import sys

from products.agent_runtime.process import SAFE_PATH, SYSTEM_READ_ONLY

SEARCH_PATH = f"{os.path.dirname(sys.executable)}:{SAFE_PATH}"
EXTRA_READ_ONLY = tuple(
    sorted(
        {
            sys.prefix,
            sys.base_prefix,
            sys.exec_prefix,
            sys.base_exec_prefix,
            os.path.dirname(os.path.dirname(os.path.realpath(sys.executable))),
        }
    )
)
READ_ONLY = SYSTEM_READ_ONLY + EXTRA_READ_ONLY
