#!/bin/bash
set -e

# El script de la cátedra descomprime y borra archivos en su propio directorio,
# pero dataset/ está montado en solo lectura: se ejecuta sobre una copia.
work=$(mktemp -d)
cp /dataset/*.json.gz "$work"/
sed "s#/docker-entrypoint-initdb.d#$work#g" /dataset/mongo-init.sh | bash
rm -f "$work"/*.json.gz
rmdir "$work"
