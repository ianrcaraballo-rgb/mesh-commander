#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/.venv/bin/python" "$HERE/mesh_commander.py" "$@"
