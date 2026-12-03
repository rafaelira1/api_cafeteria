"""Cliente da Cafeteria para a Estoque API.

Este módulo é a única fronteira entre a Cafeteria e o Estoque: sabe onde o Estoque
está, como se autenticar nele e como traduzir as respostas dele em erros HTTP da
Cafeteria. As rotas usam só estoque_url(), listar_estoque(), consultar_estoque(),
dar_baixa() e estornar().
"""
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
TIMEOUT_SEGUNDOS = 5

# Status com que o Estoque recusa a chave de serviço. Para quem chamou a Cafeteria
# isso não é erro dele: é configuração divergente entre os serviços, por isso vira 502.
RECUSAS_DA_CHAVE = frozenset({status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN})


# --- Configuração da integração ----------------------------------------------------


@dataclass(frozen=True)
class EstoqueSettings:
    """Configuração já validada da integração com o Estoque.

    repr=False mantém a chave fora de logs, tracebacks e prints do objeto.
    """

    base_url: str
    service_key: str = field(repr=False)


@lru_cache
def get_estoque_settings() -> EstoqueSettings | None:
    """Lê e valida a integração uma única vez; o lifespan a chama na subida.

    - production: ESTOQUE_API_URL é obrigatória e precisa ser HTTPS, porque a chave
      viaja em cabeçalho e vazaria em HTTP puro; SERVICE_API_KEY é obrigatória.
    - development: ESTOQUE_API_URL vazia desliga a integração (devolve None);
      preenchida, também exige a chave.

    Configuração inválida levanta RuntimeError, e o serviço não sobe.
    """
    base_url = os.getenv("ESTOQUE_API_URL", "").strip().rstrip("/")
    production = get_environment() == "production"

    # Integração desligada só é aceitável fora de produção.
    if not base_url:
        if production:
            raise RuntimeError("Configure ESTOQUE_API_URL em produção.")
        return None

    if production and urlsplit(base_url).scheme != "https":
        raise RuntimeError("ESTOQUE_API_URL deve usar HTTPS em produção.")
    return EstoqueSettings(base_url=base_url, service_key=_ler_chave_de_servico())


def _ler_chave_de_servico() -> str:
    """Devolve SERVICE_API_KEY se o formato for válido.

    A mensagem de erro cita só o nome da variável, nunca o valor recebido.
    """
    key = os.getenv("SERVICE_API_KEY", "")
    if not _chave_tem_formato_valido(key):
        raise RuntimeError(
            f"Configure SERVICE_API_KEY com pelo menos {SERVICE_KEY_MIN_LENGTH} caracteres "
            "ASCII, sem espaços (gere com secrets.token_urlsafe(32))."
        )
    return key


def _chave_tem_formato_valido(key: str) -> bool:
    """Pelo menos 32 caracteres ASCII imprimíveis, sem espaço.

    Não exige base64url de propósito: o generateValue do Render gera base64 comum
    (com + / =), e essa exigência impediria o serviço de subir.
    A mesma regra existe em estoque_api/seguranca.py: os serviços são publicados
    separadamente e o Estoque não instala este pacote.
    """
    return (
        len(key) >= SERVICE_KEY_MIN_LENGTH
        and key.isascii()
        and key.isprintable()
        and " " not in key
    )


def estoque_url() -> str | None:
    """URL base do Estoque, ou None quando a integração está desligada (só em development)."""
    settings = get_estoque_settings()
    return settings.base_url if settings else None


# --- Operações no Estoque ----------------------------------------------------------


def listar_estoque() -> list[dict]:
    return chamar("GET", "/estoque")


def consultar_estoque(product_id: int) -> dict:
    return chamar("GET", f"/estoque/{product_id}")


def dar_baixa(product_id: int, quantity: int) -> dict:
    """Baixa atômica: o Estoque responde 409 (vira 409 aqui) se não houver saldo."""
    return chamar("POST", f"/estoque/{product_id}/baixa", json={"quantity": quantity})


def estornar(product_id: int, quantity: int) -> dict:
    """Devolve ao Estoque uma quantidade já baixada (compensação de um pedido não salvo)."""
    return chamar("POST", f"/estoque/{product_id}/estorno", json={"quantity": quantity})


def chamar(method: str, path: str, **kwargs):
    """Faz uma chamada autenticada ao Estoque e devolve o corpo JSON.

    Cada etapa converte sua própria falha num HTTPException da Cafeteria:
    configuração ausente e rede fora do ar viram 503; recusa da chave, erro
    genérico e JSON inválido viram 502; 404 e 409 seguem para o cliente.
    """
    settings = _configuracao_ativa()
    response = _enviar(settings, method, path, **kwargs)
    _rejeitar_respostas_de_erro(response, method, path)
    return _ler_json(response, method, path)


def _configuracao_ativa() -> EstoqueSettings:
    """Garante que a integração está ligada antes de qualquer chamada."""
    settings = get_estoque_settings()
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A API de estoque não está configurada.",
        )
    return settings


def _enviar(settings: EstoqueSettings, method: str, path: str, **kwargs) -> httpx.Response:
    """Envia a requisição com a chave de serviço; rede fora do ar ou timeout viram 503."""
    try:
        return httpx.request(
            method,
            f"{settings.base_url}{path}",
            headers={SERVICE_KEY_HEADER: settings.service_key},
            timeout=TIMEOUT_SEGUNDOS,
            **kwargs,
        )
    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível falar com a API de estoque.",
        ) from error


def _rejeitar_respostas_de_erro(response: httpx.Response, method: str, path: str) -> None:
    """Traduz os status de erro do Estoque para erros da Cafeteria; 2xx passa direto.

    A ordem importa: a recusa da chave é checada antes do tratamento genérico (>= 400),
    para não ser confundida com uma falha qualquer do Estoque.
    """
    if response.status_code in RECUSAS_DA_CHAVE:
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


def _ler_json(response: httpx.Response, method: str, path: str) -> dict:
    """Devolve o corpo como JSON; corpo inválido vira 502 em vez de estourar como 500."""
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
