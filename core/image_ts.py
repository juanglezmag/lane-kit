"""Fecha (epoch) de la imagen de cada servicio construido de un compose: `<svc> <ts>` por linea.

Uso: docker compose -p <proyecto> ... config --format json | python3 image_ts.py [proyecto]
(sin argumento usa el `name` del config, que es el `-p` del compose)

- Solo servicios con `build`: una imagen descargada (p. ej. postgres) no sigue al codigo.
- Busca la imagen por nombre (`image:` o `<proyecto>-<svc>`), no por el ID de `compose images`:
  con el almacen de containerd ese ID no lo resuelve `docker image inspect`.
- Sin `date -d` (solo GNU): parsea el ISO de Docker en Python, valido en macOS y Linux.
- Imagen inexistente: `<svc>` sin fecha (aun no construida; `up` la construira).
"""

import datetime
import json
import re
import subprocess
import sys


def to_epoch(created: str) -> int:
    s = re.sub(r"(\.\d{6})\d+", r"\1", created.strip()).replace("Z", "+00:00")
    return int(datetime.datetime.fromisoformat(s).timestamp())


def main() -> None:
    config = json.load(sys.stdin)
    project = sys.argv[1] if len(sys.argv) > 1 else config.get("name", "")
    services = config.get("services", {})
    for svc, spec in services.items():
        if "build" not in spec:
            continue
        image = spec.get("image") or f"{project}-{svc}"
        r = subprocess.run(
            ["docker", "image", "inspect", "-f", "{{.Created}}", image], capture_output=True, text=True
        )
        ts = ""
        if r.returncode == 0 and r.stdout.strip():
            try:
                ts = str(to_epoch(r.stdout))
            except ValueError:
                ts = ""
        print(f"{svc} {ts}".rstrip())


if __name__ == "__main__":
    main()
