"""Cliente da Cafeteria para a BrasilAPI (CEP v1) e regras de entrega.

Este módulo é a única fronteira com o sistema externo: valida o CEP antes de
chamar, consulta a BrasilAPI com timeout, guarda as respostas em cache e aplica as
regras de área e taxa. As rotas usam só buscar_endereco().
"""
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass

import httpx
from fastapi import HTTPException, status


logger = logging.getLogger(__name__)

BRASILAPI_URL = "https://brasilapi.com.br/api/cep/v1"
TIMEOUT_SEGUNDOS = 5
CACHE_SEGUNDOS = 24 * 60 * 60
# Limite de CEPs guardados: impede que muitas consultas diferentes encham a memória.
CACHE_MAXIMO = 1000

CIDADE_ATENDIDA = "fortaleza"
UF_ATENDIDA = "CE"
TAXA_BAIRRO_PROXIMO = 5.0
TAXA_PADRAO = 9.0
# Escritos sem acento e em minúsculas: a comparação usa _simplificar().
BAIRROS_PROXIMOS = frozenset({
    "edson queiroz",
    "cambeba",
    "agua fria",
    "sapiranga",
    "cidade dos funcionarios",
})

# 422 escrito como número: o nome da constante mudou entre versões do Starlette.
CEP_RECUSADO = 422

# Só dígitos ASCII: \d aceitaria dígitos de outros alfabetos.
FORMATO_CEP = re.compile(r"[0-9]{5}-?[0-9]{3}")


@dataclass(frozen=True)
class EnderecoEntrega:
    cep: str
    rua: str
    bairro: str
    cidade: str
    uf: str
    taxa: float


# cep -> (instante em que expira, resposta da BrasilAPI)
_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def limpar_cache() -> None:
    with _cache_lock:
        _cache.clear()


def buscar_endereco(cep: str) -> EnderecoEntrega:
    """Valida o CEP, consulta a BrasilAPI e devolve o endereço com a taxa de entrega.

    422: formato inválido (sem chamar a BrasilAPI), CEP inexistente ou fora da área.
    503: BrasilAPI fora do ar, lenta ou com resposta inválida.
    """
    cep = normalizar_cep(cep)
    dados = _consultar_brasilapi(cep)
    cidade, uf = dados["city"], dados["state"]
    if _simplificar(cidade) != CIDADE_ATENDIDA or uf != UF_ATENDIDA:
        raise HTTPException(
            status_code=CEP_RECUSADO,
            detail="Fora da área de entrega: entregamos só em Fortaleza-CE.",
        )
    bairro = dados.get("neighborhood") or ""
    return EnderecoEntrega(
        cep=cep,
        rua=dados.get("street") or "",
        bairro=bairro,
        cidade=cidade,
        uf=uf,
        taxa=calcular_taxa(bairro),
    )


def normalizar_cep(cep: str) -> str:
    """Aceita 60811905 ou 60811-905 e devolve só os 8 dígitos.

    Nada que não seja um CEP chega à URL da BrasilAPI.
    """
    cep = cep.strip()
    if not FORMATO_CEP.fullmatch(cep):
        raise HTTPException(
            status_code=CEP_RECUSADO,
            detail="CEP inválido: informe 8 dígitos.",
        )
    return cep.replace("-", "")


def calcular_taxa(bairro: str) -> float:
    if _simplificar(bairro) in BAIRROS_PROXIMOS:
        return TAXA_BAIRRO_PROXIMO
    return TAXA_PADRAO


def _simplificar(texto: str) -> str:
    """Tira acentos, espaços extras e maiúsculas: 'Água  Fria' vira 'agua fria'."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.casefold().split())


def _consultar_brasilapi(cep: str) -> dict:
    """Devolve a resposta da BrasilAPI para o CEP, usando o cache de 24 h."""
    agora = time.monotonic()
    with _cache_lock:
        guardado = _cache.get(cep)
    if guardado and guardado[0] > agora:
        return guardado[1]

    dados = _chamar_brasilapi(cep)
    with _cache_lock:
        if len(_cache) >= CACHE_MAXIMO:
            _cache.pop(next(iter(_cache)))  # descarta o mais antigo
        _cache[cep] = (agora + CACHE_SEGUNDOS, dados)
    return dados


def _chamar_brasilapi(cep: str) -> dict:
    try:
        resposta = httpx.get(f"{BRASILAPI_URL}/{cep}", timeout=TIMEOUT_SEGUNDOS)
    except httpx.HTTPError as erro:
        logger.warning("BrasilAPI indisponível para o CEP %s: %s", cep, type(erro).__name__)
        raise _indisponivel() from erro

    if resposta.status_code == 404:
        raise HTTPException(
            status_code=CEP_RECUSADO,
            detail="CEP não encontrado.",
        )
    if resposta.status_code != 200:
        logger.warning("BrasilAPI respondeu %s para o CEP %s", resposta.status_code, cep)
        raise _indisponivel()

    try:
        dados = resposta.json()
    except ValueError as erro:
        logger.warning("BrasilAPI devolveu JSON inválido para o CEP %s", cep)
        raise _indisponivel() from erro
    # Cidade e UF decidem a área de entrega: sem elas, a resposta não serve.
    if not (
        isinstance(dados, dict)
        and isinstance(dados.get("city"), str)
        and isinstance(dados.get("state"), str)
    ):
        logger.warning("BrasilAPI devolveu resposta sem cidade/UF para o CEP %s", cep)
        raise _indisponivel()
    return dados


def _indisponivel() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Consulta de CEP indisponível no momento; tente novamente.",
    )
