import logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, status

from app.auth.config import get_environment


logger = logging.getLogger(__name__)

SERVICE_KEY_HEADER = "X-Service-Key"
SERVICE_KEY_MIN_LENGTH = 32


@dataclass(frozen=True)
class EstoqueSettings:
    base_url: str
    service_key: str = field(repr=False)


def _read_service_key() -> str:
    """Return SERVICE_API_KEY or refuse to start; the value never enters an error message.

    The same rule lives in estoque_api/seguranca.py on purpose: the two services are
    deployed independently and the Estoque does not install this package.
    """
    key = os.getenv("SERVICE_API_KEY", "")
    if len(key) < SERVICE_KEY_MIN_LENGTH or not key.isascii() or not key.isprintable() or " " in key:
        raise RuntimeError(
            f"Configure SERVICE_API_KEY com pelo menos {SERVICE_KEY_MIN_LENGTH} caracteres "
            "ASCII, sem espaços (gere com secrets.token_urlsafe(32))."
        )
    return key


@lru_cache
def get_estoque_settings() -> EstoqueSettings | None:
    """Validate the Estoque integration at startup.

    Returns None only in development with ESTOQUE_API_URL empty (integration off).
    In production the URL is mandatory and must be HTTPS, because the service key
    travels in a header and would leak over plain HTTP.
    """
    base_url = os.getenv("ESTOQUE_API_URL", "").strip().rstrip("/")
    production = get_environment() == "production"
    if not base_url:
        if production:
            raise RuntimeError("Configure ESTOQUE_API_URL em produção.")
        return None
    if production and urlsplit(base_url).scheme != "https":
        raise RuntimeError("ESTOQUE_API_URL deve usar HTTPS em produção.")
    return EstoqueSettings(base_url=base_url, service_key=_read_service_key())


def estoque_url() -> str | None:
    settings = get_estoque_settings()
    return settings.base_url if settings else None


def chamar(method: str, path: str, **kwargs):
    settings = get_estoque_settings()
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A API de estoque não está configurada.",
        )
    try:
        response = httpx.request(
            method,
            f"{settings.base_url}{path}",
            headers={SERVICE_KEY_HEADER: settings.service_key},
            timeout=5,
            **kwargs,
        )
    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível falar com a API de estoque.",
        ) from error
    if response.status_code in (401, 403):
        # CUIDADO: logar só método, caminho e status; nunca a chave nem os cabeçalhos.
        logger.error(
            "Estoque recusou a chave de serviço: %s %s -> %s",
            method, path, response.status_code,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Erro de configuração na integração com o estoque.",
        )
    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produto não encontrado no estoque.",
        )
    if response.status_code == 409:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Estoque insuficiente para esse pedido.",
        )
    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="A API de estoque respondeu com erro.",
        )
    return _corpo_json(response, method, path)


def _corpo_json(response: httpx.Response, method: str, path: str) -> dict:
    try:
        return response.json()
    except ValueError as error:
        logger.error(
            "Estoque devolveu JSON inválido: %s %s -> %s",
            method, path, response.status_code,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="A API de estoque devolveu uma resposta inválida.",
        ) from error


def consultar_estoque(product_id: int) -> dict:
    return chamar("GET", f"/estoque/{product_id}")


def dar_baixa(product_id: int, quantity: int) -> dict:
    return chamar("POST", f"/estoque/{product_id}/baixa", json={"quantity": quantity})
