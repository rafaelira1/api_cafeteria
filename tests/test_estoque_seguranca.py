import secrets

import pytest
from fastapi.testclient import TestClient

from estoque_api.main import app, estoque as dados_estoque


CHAVE = secrets.token_urlsafe(32)
CABECALHO = "X-Service-Key"
ROTAS_DE_DADOS = [
    ("GET", "/estoque"),
    ("GET", "/estoque/1"),
    ("POST", "/estoque/1/baixa"),
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", CHAVE)
    return TestClient(app)


def chamar(client, metodo, caminho, **kwargs):
    return client.request(metodo, caminho, json={"quantity": 1}, **kwargs)


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS_DE_DADOS)
def test_sem_chave_retorna_401(client, metodo, caminho):
    assert chamar(client, metodo, caminho).status_code == 401


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS_DE_DADOS)
def test_chave_errada_retorna_401(client, metodo, caminho):
    resposta = chamar(client, metodo, caminho, headers={CABECALHO: secrets.token_urlsafe(32)})

    assert resposta.status_code == 401


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS_DE_DADOS)
def test_cabecalho_vazio_retorna_401(client, metodo, caminho):
    assert chamar(client, metodo, caminho, headers={CABECALHO: ""}).status_code == 401


def test_chave_de_mesmo_tamanho_mas_diferente_retorna_401(client):
    quase = CHAVE[:-1] + ("A" if CHAVE[-1] != "A" else "B")

    assert client.get("/estoque", headers={CABECALHO: quase}).status_code == 401


def test_ausente_e_errada_nao_se_distinguem(client):
    ausente = client.get("/estoque")
    errada = client.get("/estoque", headers={CABECALHO: secrets.token_urlsafe(32)})

    assert ausente.json() == errada.json()


def test_baixa_sem_chave_nao_altera_o_saldo(client):
    antes = dados_estoque[1]["quantity"]

    client.post("/estoque/1/baixa", json={"quantity": 1})

    assert dados_estoque[1]["quantity"] == antes


def test_chave_correta_libera_as_rotas(client):
    headers = {CABECALHO: CHAVE}

    assert client.get("/estoque", headers=headers).status_code == 200
    assert client.get("/estoque/1", headers=headers).status_code == 200


def test_health_e_raiz_continuam_publicos(client):
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200


def test_chave_vazia_no_ambiente_nao_deixa_passar_requisicao_sem_cabecalho(monkeypatch):
    """Regressão de S1: compare_digest(b"", b"") é verdadeiro."""
    monkeypatch.setenv("SERVICE_API_KEY", "")
    client = TestClient(app)

    assert client.get("/estoque").status_code == 401
    assert client.get("/estoque", headers={CABECALHO: ""}).status_code == 401


@pytest.mark.parametrize(
    "valor",
    [None, "", "curta-demais", "a" * 31, "a" * 20 + " " + "b" * 20],
)
def test_subida_falha_sem_chave_de_servico_valida(monkeypatch, valor):
    if valor is None:
        monkeypatch.delenv("SERVICE_API_KEY", raising=False)
    else:
        monkeypatch.setenv("SERVICE_API_KEY", valor)

    with pytest.raises(RuntimeError, match="SERVICE_API_KEY") as erro:
        with TestClient(app):
            pass
    assert not valor or valor not in str(erro.value)


def test_subida_com_chave_valida(monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", CHAVE)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
