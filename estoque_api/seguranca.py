"""Autenticação serviço-a-serviço da Estoque API.

Só a Cafeteria conhece a SERVICE_API_KEY, e toda rota de dados do Estoque exige que
ela venha no cabeçalho X-Service-Key. A mesma regra de formato existe em
app/estoque.py de propósito: os serviços são publicados separadamente e o Estoque
não instala o pacote da Cafeteria.
"""
import hmac
import os
from functools import lru_cache

from fastapi import Header, HTTPException, status


SERVICE_KEY_HEADER = "X-Service-Key"
SERVICE_KEY_MIN_LENGTH = 32


@lru_cache
def get_service_key() -> bytes:
    """Lê e valida SERVICE_API_KEY uma única vez; o lifespan a chama na subida.

    Chave inválida levanta RuntimeError, e o serviço não sobe. A mensagem cita só o
    nome da variável, nunca o valor. O retorno é bytes porque é assim que
    exigir_chave_de_servico() a compara.
    """
    key = os.getenv("SERVICE_API_KEY", "")
    if not _chave_tem_formato_valido(key):
        raise RuntimeError(
            f"Configure SERVICE_API_KEY com pelo menos {SERVICE_KEY_MIN_LENGTH} caracteres "
            "ASCII, sem espaços (gere com secrets.token_urlsafe(32))."
        )
    return key.encode("ascii")


def exigir_chave_de_servico(
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
) -> None:
    """Dependência FastAPI: deixa passar só requisições com a chave de serviço correta.

    Chave ausente, vazia ou errada recebe o mesmo 401 com a mesma mensagem, para
    quem chama não descobrir qual das três falhou.
    """
    # CUIDADO: o cabeçalho ausente ou vazio precisa ser recusado aqui, antes da
    # comparação. Com default="" e SERVICE_API_KEY vazia, compare_digest(b"", b"")
    # seria verdadeiro e qualquer requisição passaria (falha S1 do levantamento).
    if not x_service_key or not _e_a_chave_correta(x_service_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chave de serviço ausente ou inválida.",
        )


def _e_a_chave_correta(recebida: str) -> bool:
    """Compara em tempo constante, para o tempo de resposta não revelar a chave aos poucos."""
    return hmac.compare_digest(recebida.encode("utf-8"), get_service_key())


def _chave_tem_formato_valido(key: str) -> bool:
    """Pelo menos 32 caracteres ASCII imprimíveis, sem espaço.

    Não exige base64url de propósito: o generateValue do Render gera base64 comum
    (com + / =), e essa exigência impediria o serviço de subir.
    """
    return (
        len(key) >= SERVICE_KEY_MIN_LENGTH
        and key.isascii()
        and key.isprintable()
        and " " not in key
    )
