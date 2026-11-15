# AGENTS.md — convenciones para humanos y asistentes de IA

Leé `PLAN.md` antes de tocar nada. Este archivo resume lo que el código de los tres integrantes debe cumplir para verse escrito por una sola persona. Quien abre el PR tiene que poder explicar cada línea.

## Plantilla de servicio Python (idéntica en todos)

```
services/<nombre>/
├── Dockerfile          # multi-stage con uv, usuario no-root; shared/ entra por additional_contexts
├── pyproject.toml  uv.lock
├── app/
│   ├── main.py         # FastAPI + lifespan
│   ├── config.py       # hereda de dcicflix_shared.config
│   └── routers/ o handlers/
└── tests/
```

- Todo servicio expone `/health` (proceso vivo) y `/ready` (dependencias alcanzables).
- Al arrancar: declarar la topología con `declare_topology()`, suscribirse y **después** leer `system_state`.

## Uso obligatorio de `shared/` (`dcicflix_shared`)

- Configuración: `config.py` (pydantic-settings). Nada de `os.environ` suelto.
- Logging: `logging.py`. Nada de `print` ni de `logging.basicConfig` propio.
- Mongo: `mongo.py`. Rabbit: `messaging.py`. Estado: `state.py`.
- Mensajes y documentos: modelos de `contracts/`. No redefinir esquemas en un servicio.
- Si falta algo en `shared/`, se agrega ahí (con review de los tres), no se duplica.

## Formatos

- **Logs**: JSON, una línea por evento, con `ts`, `level`, `service`, `msg`, `correlation_id`.
- **Errores de la API**: `{"error": {"code": "CATALOG_NOT_READY", "message": "..."}}`. Códigos en `MAYUSCULAS_CON_GUION_BAJO`.
- **Correlación**: `X-Request-ID` se propaga a logs y al `correlation_id` de los mensajes.

## Idioma

- Inglés: identificadores, nombres de archivo, mensajes de log.
- Español: comentarios, documentación, commits, textos de la UI.

## Dependencias

- Versiones **exactas** en todos lados (Python, npm, imágenes Docker). Nada de `latest` ni rangos.
- Una dependencia nueva necesita justificación en el PR. Sin dependencias sin usar (`deptry`, `knip`).
- Un solo lenguaje de backend: Python 3.12.

## Comentarios

- Solo explican un porqué no obvio (trampas de PLAN.md §4.6, decisiones no evidentes).
- Prohibido repetir lo que dice el código, dejar código comentado, `TODO` o texto tipo "Here we…".

## Git

- Ramas cortas `feat/<área>-<descripción>` o `fix/…`; Conventional Commits en español; squash merge.
- Nunca se pushea a `main`. Un review obligatorio de otro integrante.

## Cómo correr las verificaciones

```bash
pre-commit run --all-files          # ruff, formato y checks básicos
cd services/<nombre> && uv run python -m pytest   # `python -m` pone el servicio en sys.path
docker compose build
```

## Qué NO hacer

- No modificar `dataset/` (material de la cátedra) ni usar Git LFS.
- No crear `docker-compose.override.yml` (Compose lo carga solo); para desarrollo, `docker-compose.dev.yml` con `-f`.
- No escribir sobre las colecciones crudas ni conectar el frontend a Mongo.
- No agregar lógica, archivos o configuraciones que el hito en curso no use.
- No pegar código generado sin adaptarlo ni dejar manejo de errores que no aplica.
