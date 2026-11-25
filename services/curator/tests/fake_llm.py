from dcicflix_shared.llm import LlmInvalidResponseError


class FakeLlm:
    """Responde según el texto de la reseña; `None` simula una respuesta que nunca validó."""

    model = "fake-llm"

    def __init__(self, ratings: dict[str, int | None] | None = None, default: int = 4) -> None:
        self.ratings = ratings or {}
        self.default = default
        self.calls: list[dict] = []

    async def complete(self, response_model, *, task, prompt_version, system, user):
        self.calls.append({"task": task, "system": system, "user": user})
        text = user.removeprefix('Review: "').removesuffix('"')
        rating = self.ratings.get(text, self.default)
        if rating is None:
            raise LlmInvalidResponseError("no valid response")
        return response_model(rating=rating, confidence=0.9, rationale="Clear tone.")
