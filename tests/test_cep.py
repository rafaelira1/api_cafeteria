"""Integração com a BrasilAPI: a BrasilAPI é simulada, nenhum teste usa a rede."""
import secrets

import httpx
import pytest
from fastapi.testclient import TestClient

from app import cep
from app.auth.config import get_auth_settings
from app.auth.dependencies import get_current_user
from app.main import app
from app.models import User, UserRole


UNIFOR = {
    "cep": "60811905", "state": "CE", "city": "Fortaleza",
    "neighborhood": "Edson Queiroz", "street": "Avenida Washington Soares 1321",
    "service": "open-cep",
}
MEIRELES = {
    "cep": "60160230", "state": "CE", "city": "Fortaleza",
    "neighborhood": "Meireles", "street": "Avenida Dom Luís", "service": "widenet",
}
SAO_PAULO = {
    "cep": "01310100", "state": "SP", "city": "São Paulo",
    "neighborhood": "Bela Vista", "street": "Avenida Paulista", "service": "viacep",
}


class BrasilApiFalsa:
    """Substitui httpx.get: responde com o que o teste configurar e conta as chamadas."""

    def __init__(self):
        self.chamadas = []
        self.resposta = httpx.Response(200, json=UNIFOR)
        self.erro = None

    def __call__(self, url, timeout):
        self.chamadas.append(url)
        assert timeout == cep.TIMEOUT_SEGUNDOS
        if self.erro:
            raise self.erro
        return self.resposta


@pytest.fixture(autouse=True)
def brasilapi(monkeypatch):
    falsa = BrasilApiFalsa()
    monkeypatch.setattr(cep.httpx, "get", falsa)
    cep.limpar_cache()
    yield falsa
    cep.limpar_cache()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AUTH_JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("AUTH_ENVIRONMENT", "development")
    monkeypatch.setenv("AUTH_ALLOW_INSECURE_HTTP", "false")
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "https://testserver")
    get_auth_settings.cache_clear()
    yield TestClient(app, base_url="https://testserver")
    app.dependency_overrides.pop(get_current_user, None)
    get_auth_settings.cache_clear()


def logar_como_cliente():
    app.dependency_overrides[get_current_user] = lambda: User(
        id=3, name="Ana", email="ana@a.com", role=UserRole.CUSTOMER, is_active=True
    )


def status_de(funcao, *args):
    with pytest.raises(cep.HTTPException) as erro:
        funcao(*args)
    return erro.value.status_code, erro.value.detail


# --- Regras de entrega -------------------------------------------------------------


def test_bairro_proximo_paga_5(brasilapi):
    endereco = cep.buscar_endereco("60811905")

    assert endereco == cep.EnderecoEntrega(
        cep="60811905", rua="Avenida Washington Soares 1321", bairro="Edson Queiroz",
        cidade="Fortaleza", uf="CE", taxa=5.0,
    )
    assert brasilapi.chamadas == [f"{cep.BRASILAPI_URL}/60811905"]


def test_demais_bairros_pagam_9(brasilapi):
    brasilapi.resposta = httpx.Response(200, json=MEIRELES)

    assert cep.buscar_endereco("60160230").taxa == 9.0


@pytest.mark.parametrize("bairro", ["ÁGUA FRIA", "agua fria", "  Cidade dos  Funcionários "])
def test_bairro_compara_sem_acento_e_sem_maiusculas(bairro):
    assert cep.calcular_taxa(bairro) == 5.0


def test_cep_com_hifen_e_aceito(brasilapi):
    assert cep.buscar_endereco("60811-905").cep == "60811905"
    assert brasilapi.chamadas == [f"{cep.BRASILAPI_URL}/60811905"]


def test_fora_de_fortaleza_e_recusado(brasilapi):
    brasilapi.resposta = httpx.Response(200, json=SAO_PAULO)

    assert status_de(cep.buscar_endereco, "01310100") == (
        422, "Fora da área de entrega: entregamos só em Fortaleza-CE."
    )


# --- Validação antes da chamada externa --------------------------------------------


@pytest.mark.parametrize(
    "invalido",
    ["6081190", "608119055", "abcdefgh", "60811 905", "60-811905", "٦٠٨١١٩٠٥", "60811905/../x"],
)
def test_cep_invalido_nao_chama_a_brasilapi(brasilapi, invalido):
    assert status_de(cep.buscar_endereco, invalido)[0] == 422
    assert brasilapi.chamadas == []


# --- Falhas da BrasilAPI -----------------------------------------------------------


def test_cep_inexistente_vira_422(brasilapi):
    brasilapi.resposta = httpx.Response(404, json={"message": "Todos os serviços de CEP retornaram erro."})

    assert status_de(cep.buscar_endereco, "00000000") == (422, "CEP não encontrado.")


@pytest.mark.parametrize(
    "erro", [httpx.ConnectTimeout("lenta"), httpx.ConnectError("fora do ar")]
)
def test_brasilapi_fora_do_ar_vira_503(brasilapi, erro):
    brasilapi.erro = erro

    assert status_de(cep.buscar_endereco, "60811905")[0] == 503


@pytest.mark.parametrize(
    "resposta",
    [
        httpx.Response(500, json={"message": "erro"}),
        httpx.Response(429, json={"message": "limite"}),
        httpx.Response(200, content=b"<html>nao e json</html>"),
        httpx.Response(200, json=["lista"]),
        httpx.Response(200, json={"cep": "60811905", "state": "CE"}),  # sem cidade
    ],
)
def test_resposta_ruim_da_brasilapi_vira_503(brasilapi, resposta):
    brasilapi.resposta = resposta

    assert status_de(cep.buscar_endereco, "60811905")[0] == 503


# --- Cache -------------------------------------------------------------------------


def test_mesmo_cep_nao_gera_nova_chamada(brasilapi):
    cep.buscar_endereco("60811905")
    cep.buscar_endereco("60811-905")

    assert len(brasilapi.chamadas) == 1


def test_cache_expira_em_24h(brasilapi, monkeypatch):
    agora = 1000.0
    monkeypatch.setattr(cep.time, "monotonic", lambda: agora)
    cep.buscar_endereco("60811905")

    agora += cep.CACHE_SEGUNDOS + 1
    cep.buscar_endereco("60811905")

    assert len(brasilapi.chamadas) == 2


def test_erro_nao_fica_em_cache(brasilapi):
    brasilapi.erro = httpx.ConnectError("fora do ar")
    status_de(cep.buscar_endereco, "60811905")

    brasilapi.erro = None
    assert cep.buscar_endereco("60811905").taxa == 5.0
    assert len(brasilapi.chamadas) == 2


def test_cache_tem_tamanho_maximo(brasilapi, monkeypatch):
    monkeypatch.setattr(cep, "CACHE_MAXIMO", 2)
    for numero in ("60811905", "60811906", "60811907"):
        cep.buscar_endereco(numero)

    assert len(cep._cache) == 2
    assert "60811905" not in cep._cache  # o mais antigo saiu


# --- Endpoint GET /delivery/cep/{cep} ----------------------------------------------


def test_endpoint_exige_login(client, brasilapi):
    assert client.get("/delivery/cep/60811905").status_code == 401
    assert brasilapi.chamadas == []


def test_endpoint_devolve_endereco_e_taxa(client):
    logar_como_cliente()

    resposta = client.get("/delivery/cep/60811-905")

    assert resposta.status_code == 200
    assert resposta.json() == {
        "cep": "60811905", "rua": "Avenida Washington Soares 1321",
        "bairro": "Edson Queiroz", "cidade": "Fortaleza", "uf": "CE", "taxa": 5.0,
    }


def test_endpoint_cep_invalido(client, brasilapi):
    logar_como_cliente()

    resposta = client.get("/delivery/cep/123")

    assert resposta.status_code == 422
    assert resposta.json() == {"detail": "CEP inválido: informe 8 dígitos."}
    assert brasilapi.chamadas == []


def test_endpoint_brasilapi_fora_do_ar(client, brasilapi):
    logar_como_cliente()
    brasilapi.erro = httpx.ConnectTimeout("lenta")

    assert client.get("/delivery/cep/60811905").status_code == 503
