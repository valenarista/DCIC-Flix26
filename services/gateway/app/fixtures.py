"""Respuestas de ejemplo de los endpoints de PLAN.md §5.1 que todavía no tienen
implementación. Cada hito reemplaza el uso de estas constantes por la lógica real; cuando
no quede ninguna referencia, este módulo se elimina."""

MOVIE_ID = "573a1390f29313caabcd4135"

CHAT_STREAM = [
    'event: token\ndata: {"text": "Te recomiendo "}\n\n',
    'event: token\ndata: {"text": "The Great Train Robbery."}\n\n',
    f'event: done\ndata: {{"movie_ids": ["{MOVIE_ID}"]}}\n\n',
]
