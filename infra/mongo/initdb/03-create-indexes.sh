#!/bin/bash
set -e

# interaction_log solo sirve para que la interfaz consulte el estado de un voto recién enviado
# (GET /api/interactions/{id}); sin vencimiento crece un documento por voto para siempre.
# Va en el initdb porque el usuario del ingest-worker no tiene permiso para crear índices.
mongosh --quiet dcicflix <<'JS'
db.interaction_log.createIndex(
  { processed_at: 1 },
  { name: "processed_at_ttl", expireAfterSeconds: 30 * 24 * 3600 },
);
JS
