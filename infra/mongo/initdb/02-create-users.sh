#!/bin/bash
set -e

# Un usuario por servicio con los privilegios mínimos de PLAN.md §5.3. Corre contra el
# mongod temporal del initdb, que todavía no exige autenticación.
#
# El gateway solo lee y el curator es dueño del catálogo: publica renombrando colecciones
# (renameCollectionSameDB se otorga sobre la base entera), así que conserva readWrite. El
# resto recibe un rol propio con acceso solo a las colecciones que usa.
mongosh --quiet admin <<'JS'
const raw = "peliculas-proyectos";
const clean = "dcicflix";
const READ = ["find"];
const UPSERT = ["find", "insert", "update"];

const roles = {
  ingestRole: {
    reviews: UPSERT,
    interaction_log: UPSERT,
    movies: READ,
    system_state: READ,
  },
  recommenderRole: {
    movies: READ,
    reviews: READ,
    system_state: UPSERT,
  },
  assistantRole: {
    movies: READ,
    llm_cache: UPSERT,
  },
};
for (const [role, collections] of Object.entries(roles)) {
  const privileges = Object.entries(collections).map(([collection, actions]) => ({
    resource: { db: clean, collection },
    actions,
  }));
  db.createRole({ role, privileges, roles: [] });
}

const users = {
  gateway: [{ role: "read", db: raw }, { role: "read", db: clean }],
  curator: [{ role: "read", db: raw }, { role: "readWrite", db: clean }],
  ingest: [{ role: "ingestRole", db: "admin" }],
  recommender: [{ role: "recommenderRole", db: "admin" }],
  assistant: [{ role: "assistantRole", db: "admin" }],
};
for (const [name, userRoles] of Object.entries(users)) {
  db.createUser({
    user: name,
    pwd: process.env[`MONGO_${name.toUpperCase()}_PASSWORD`],
    roles: userRoles,
  });
}
JS
