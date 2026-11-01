#!/bin/bash
# akkoma-backup.sh — respaldo nocturno CIFRADO de asamblea.social al repo PRIVADO bckups
# Versión s2 (2026-10-31): todo se cifra con age (destinatario en /etc/asamblea-respaldos); en el repo solo hay .age;
#   incluye Mumble (antes mumble-backup.sh); cada archivo se verifica descifrándolo; historial de un solo commit.
# Restaurar: ver README.md del repo (age -d -i identidad-age.txt ARCHIVO.age > ARCHIVO).
set -euo pipefail
umask 077

BACKUP_DIR="/home/nombre/bckups"
CFGD="/etc/asamblea-respaldos"
DEST="$(cat "$CFGD/destinatario-age.txt")"
IDENT="$CFGD/identidad-age.txt"
DATE=$(date +%Y-%m-%d)
KEEP_DAYS=7
SECRETOS=(/etc/voz-bridge.conf /etc/meilisearch.env
          /srv/etherpad-lite/settings.json /srv/etherpad-lite/APIKEY.txt /srv/etherpad-lite/SESSIONKEY.txt
          /root/.my.cnf /root/.pgpass
          /etc/conduwuit/conduwuit.toml /etc/conduwuit/admin-inicial.txt
          /etc/matrix-idp/idp.conf /etc/matrix-idp/firma.pem)
MATRIX_DB=var/lib/private/conduwuit
MATRIX_PARADO=0
ST=$(mktemp -d /var/tmp/respaldo.XXXXXX)
reanudar_matrix() { if [ "$MATRIX_PARADO" = 1 ]; then systemctl start conduwuit || true; MATRIX_PARADO=0; fi; }
limpiar() { reanudar_matrix; find "$ST" -type f -exec shred -u {} + 2>/dev/null || true; rm -rf "$ST"; }
trap limpiar EXIT

cd "$ST"
# 1. PostgreSQL (Akkoma) y MariaDB (Etherpad)
pg_dump -U akkoma -h localhost akkoma | gzip > "akkoma-db-${DATE}.sql.gz"
mysqldump --single-transaction -u ether pad | gzip > "etherpad-db-${DATE}.sql.gz"
# 2. Configuración y secretos
tar -czf "akkoma-etc-${DATE}.tar.gz" -C / etc/akkoma
EXISTEN=()
for f in "${SECRETOS[@]}"; do [ -f "$f" ] && EXISTEN+=("${f#/}"); done
tar -czf "servicios-etc-${DATE}.tar.gz" -C / "${EXISTEN[@]}"
# 3. Uploads y static de Akkoma
tar -czf "akkoma-uploads-${DATE}.tar.gz" -C / var/lib/akkoma/uploads var/lib/akkoma/static
# 4. Mumble (antes en mumble-backup.sh)
tar -czf "mumble-${DATE}.tar.gz" -C / var/lib/mumble-server/mumble-server.sqlite etc/mumble-server.ini etc/mumble-auth.conf
# 5. Matrix (Continuwuity): copia OFFLINE consistente
if [ -d "/$MATRIX_DB" ]; then
  if systemctl is-active --quiet conduwuit; then systemctl stop conduwuit; MATRIX_PARADO=1; fi
  tar -czf "matrix-db-${DATE}.tar.gz" -C / "$MATRIX_DB"
  reanudar_matrix
  ESPERA=0
  for i in $(seq 1 30); do
    if curl -sf -o /dev/null -m 3 http://127.0.0.1:8008/_matrix/client/versions; then ESPERA=$i; break; fi
    sleep 1
  done
  if [ "$ESPERA" -gt 0 ]; then echo "Matrix: copia hecha; responde de nuevo tras ${ESPERA} intento(s)"
  else echo "AVISO: Matrix no responde 30 s después de la copia"; fi
fi

# 6. Cifrar hacia el repo y verificar cada archivo descifrándolo
for f in ./*-"${DATE}".*; do
  n="${f#./}"
  age -r "$DEST" -o "$BACKUP_DIR/$n.age" "$f"
  a=$(sha256sum "$f" | cut -d' ' -f1)
  b=$(age -d -i "$IDENT" "$BACKUP_DIR/$n.age" | sha256sum | cut -d' ' -f1)
  if [ "$a" != "$b" ]; then echo "ERROR: la verificación de $n falló"; exit 1; fi
done
chown nombre:nombre "$BACKUP_DIR"/*-"${DATE}".*.age
chmod 600 "$BACKUP_DIR"/*-"${DATE}".*.age

# 7. Llave pública e instrucciones dentro del repo
cp "$CFGD/destinatario-age.txt" "$BACKUP_DIR/llave-publica-age.txt"
cat > "$BACKUP_DIR/README.md" << 'README'
# bckups — respaldos nocturnos CIFRADOS de asamblea.social

Todos los archivos están cifrados con age. Solo se pueden leer con la llave privada
(identidad-age.txt), que vive en /etc/asamblea-respaldos/ del servidor y en el gestor de
contraseñas de la administración. La llave pública está en llave-publica-age.txt.

## Restaurar un archivo

    age -d -i identidad-age.txt ARCHIVO.age > ARCHIVO

## Contenido de cada noche

- akkoma-db-FECHA.sql.gz      volcado de PostgreSQL (Akkoma)
- etherpad-db-FECHA.sql.gz    volcado de MariaDB (Etherpad)
- akkoma-etc-FECHA.tar.gz     /etc/akkoma
- servicios-etc-FECHA.tar.gz  secretos de voz, Meilisearch, Etherpad, clientes de BD y Matrix
- akkoma-uploads-FECHA.tar.gz archivos subidos y static de Akkoma
- mumble-FECHA.tar.gz         BD de murmur, mumble-server.ini y mumble-auth.conf
- matrix-db-FECHA.tar.gz      BD de Continuwuity (copia offline; restaurar: detener conduwuit,
                              extraer en / y arrancar)

El historial se reemplaza cada noche (un solo commit): se conservan los últimos 7 días.
README

# 8. Rotación y publicación
find "$BACKUP_DIR" -maxdepth 1 -name "*.age" -mtime +${KEEP_DAYS} -delete
if [ "${PUBLICAR:-1}" = 1 ]; then /usr/local/bin/respaldo-publicar.sh; fi
echo "Backup completado: ${DATE} $(date -u +%T) UTC"
