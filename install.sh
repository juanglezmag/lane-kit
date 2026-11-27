#!/usr/bin/env bash
# Instalacion global de lane (una vez por maquina). Despues, en cada repo: lane init
#   ./install.sh [--only=claude,codex,kiro] [--skills-from=~/.kiro/skills] [--no-bin]
set -euo pipefail
exec python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/bin/lane" install "$@"
