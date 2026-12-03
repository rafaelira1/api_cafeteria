"""Testes da chave de serviço do lado do Estoque (estoque_api/seguranca.py).

Chamam a Estoque API diretamente, sem passar pela Cafeteria, como faria alguém
na internet tentando usar o serviço publicado. O lado da Cafeteria (envio da
chave e tradução para 502) é testado em test_estoque.py.
"""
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
    """Estoque configurado com CHAVE; sem `with`, o lifespan não roda e a chave é lida
    na primeira requisição."""
    monkeypatch.setenv("SERVICE_API_KEY", CHAVE)
    return TestClient(app)


def requisitar(client, metodo, caminho, **kwargs):
    """Chama qualquer rota de dados; o corpo vai sempre porque a baixa (POST) o exige
    e os GETs o ignoram."""
    return client.request(metodo, caminho, json={"quantity": 1}, **kwargs)


# --- Requisições recusadas -------------------------------------------------------


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS_DE_DADOS)
def test_sem_chave_retorna_401(client, metodo, caminho):
    assert requisitar(client, metodo, caminho).status_code == 401


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS_DE_DADOS)
def test_chave_errada_retorna_401(client, metodo, caminho):
    resposta = requisitar(client, metodo, caminho, headers={CABECALHO: secrets.token_urlsafe(32)})

    assert resposta.status_code == 401


@pytest.mark.parametrize(("metodo", "caminho"), ROTAS_DE_DADOS)
def test_cabecalho_vazio_retorna_401(client, metodo, caminho):
    assert requisitar(client, metodo, caminho, headers={CABECALHO: ""}).status_code == 401


def test_chave_de_mesmo_tamanho_mas_diferente_retorna_401(client):
    # Troca só o último caractere: prova que a comparação olha o conteúdo inteiro,
    # não apenas o tamanho ou um prefixo.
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


def test_chave_vazia_no_ambiente_nao_deixa_passar_requisicao_sem_cabecalho(monkeypatch):
    """Regressão da falha S1: compare_digest(b"", b"") é verdadeiro."""
    monkeypatch.setenv("SERVICE_API_KEY", "")
    client = TestClient(app)

    assert client.get("/estoque").status_code == 401
    assert client.get("/estoque", headers={CABECALHO: ""}).status_code == 401


# --- Requisições aceitas ---------------------------------------------------------


def test_chave_correta_libera_as_rotas(client):
    headers = {CABECALHO: CHAVE}

    assert client.get("/estoque", headers=headers).status_code == 200
    assert client.get("/estoque/1", headers=headers).status_code == 200


def test_health_e_raiz_continuam_publicos(client):
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200


# --- Subida do serviço -----------------------------------------------------------


@pytest.mark.parametrize(
    "valor",
    [None, "", "curta-demais", "a" * 31, "a" * 20 + " " + "b" * 20],
)
def test_subida_falha_sem_chave_de_servico_valida(monkeypatch, valor):
    if valor is None:
        monkeypatch.delenv("SERVICE_API_KEY", raising=False)
    else:
        monkeypatch.setenv("SERVICE_API_KEY", valor)

    # Com `with`, o TestClient executa o lifespan, que é onde a chave é validada.
    with pytest.raises(RuntimeError, match="SERVICE_API_KEY") as erro:
        with TestClient(app):
            pass
    # A mensagem nunca ecoa o valor recusado (o caso vazio não tem o que vazar).
    assert not valor or valor not in str(erro.value)


def test_subida_com_chave_valida(monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", CHAVE)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
