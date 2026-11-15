#!/bin/bash
set -e

# Un usuario por servicio con los roles mínimos de PLAN.md §5.3. Corre contra el
# mongod temporal del initdb, que todavía no exige autenticación.
mongosh --quiet admin <<'JS'
const raw = "peliculas-proyectos";
const clean = "dcicflix";
const users = {
  gateway: [{ role: "read", db: raw }, { role: "read", db: clean }],
  curator: [{ role: "read", db: raw }, { role: "readWrite", db: clean }],
  ingest: [{ role: "readWrite", db: clean }],
  recommender: [{ role: "readWrite", db: clean }],
  assistant: [{ role: "readWrite", db: clean }],
};
for (const [name, roles] of Object.entries(users)) {
  db.createUser({ user: name, pwd: process.env[`MONGO_${name.toUpperCase()}_PASSWORD`], roles });
}
JS
