#!/bin/bash
# respaldo-publicar.sh — publica bckups como UN SOLO commit (el historial se reemplaza cada vez).
#   Solo se publican archivos .age, README.md y llave-publica-age.txt; cualquier otro archivo se tritura.
set -euo pipefail
B=/home/nombre/bckups
cd "$B"
DATE=$(date +%Y-%m-%d)
find "$B" -maxdepth 1 -type f ! -name '*.age' ! -name 'README.md' ! -name 'llave-publica-age.txt' -exec shred -u {} +
git checkout -q --orphan publicar-tmp
git add -A
git commit -q -m "backup ${DATE} (cifrado con age; historial de un solo commit)"
git branch -D main > /dev/null 2>&1 || true
git branch -m main
git push -q -f origin main
git reflog expire --expire=now --all
git gc -q --prune=now
echo "Publicado: $(git rev-parse --short HEAD) — $(git ls-files | wc -l) archivos"
