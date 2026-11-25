import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.translate.translator import Translator
from dcicflix_shared.contracts.assistant import TranslateRequest, TranslateResponse
from dcicflix_shared.llm import LlmError, LlmUnavailableError

router = APIRouter(tags=["translate"])
logger = logging.getLogger(__name__)


def llm_error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


@router.post("/translate", response_model=TranslateResponse)
async def translate(body: TranslateRequest, request: Request) -> TranslateResponse | JSONResponse:
    translator: Translator = request.app.state.translator
    try:
        items = await translator.translate(body.items, body.target_lang)
    except LlmUnavailableError as exc:
        logger.error("translation failed, llm unavailable: %s", exc)
        return llm_error(503, "LLM_UNAVAILABLE", "El modelo de lenguaje no está disponible")
    except LlmError as exc:
        logger.error("translation failed, llm rejected the request: %s", exc)
        return llm_error(502, "LLM_ERROR", "El modelo de lenguaje rechazó el pedido")
    return TranslateResponse(target_lang=body.target_lang, items=items)
