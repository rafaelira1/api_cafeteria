"""Testes da chave de serviço do lado do Estoque (estoque_api/seguranca.py).

Chamam a Estoque API diretamente, sem passar pela Cafeteria, como faria alguém
na internet tentando usar o serviço publicado. O lado da Cafeteria (envio da
chave e tradução para 502) é testado em test_estoque.py.
"""
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from estoque_api.main import app


CHAVE = secrets.token_urlsafe(32)
CABECALHO = "X-Service-Key"
ROTAS_DE_DADOS = [
    ("GET", "/estoque"),
    ("GET", "/estoque/1"),
    ("POST", "/estoque/1/baixa"),
    ("POST", "/estoque/1/estorno"),
]


@pytest.fixture(autouse=True)
def saldo(banco_do_estoque):
    """Todo teste daqui usa o banco temporário do Estoque; saldo(product_id) lê o saldo."""
    return banco_do_estoque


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


@pytest.mark.parametrize("operacao", ["baixa", "estorno"])
def test_movimento_sem_chave_nao_altera_o_saldo(client, saldo, operacao):
    antes = saldo(1)

    client.post(f"/estoque/1/{operacao}", json={"quantity": 1})

    assert saldo(1) == antes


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


# --- Baixa atômica e estorno (Estoque em SQLite) ---------------------------------


def test_baixa_desconta_e_estorno_devolve(client, saldo):
    headers = {CABECALHO: CHAVE}

    baixa = client.post("/estoque/1/baixa", json={"quantity": 5}, headers=headers)
    assert baixa.status_code == 200
    assert baixa.json()["quantity"] == 35
    assert saldo(1) == 35

    estorno = client.post("/estoque/1/estorno", json={"quantity": 5}, headers=headers)
    assert estorno.status_code == 200
    assert estorno.json()["quantity"] == 40
    assert saldo(1) == 40


def test_baixa_maior_que_o_saldo_retorna_409_sem_alterar(client, saldo):
    headers = {CABECALHO: CHAVE}

    resposta = client.post("/estoque/1/baixa", json={"quantity": 41}, headers=headers)

    assert resposta.status_code == 409
    assert saldo(1) == 40


def test_baixa_nunca_deixa_o_saldo_negativo(client, saldo):
    # 40 doses: quatro baixas de 10 passam, a quinta é recusada e o saldo para em zero
    headers = {CABECALHO: CHAVE}
    codigos = [
        client.post("/estoque/1/baixa", json={"quantity": 10}, headers=headers).status_code
        for _ in range(5)
    ]

    assert codigos == [200, 200, 200, 200, 409]
    assert saldo(1) == 0


def test_baixa_de_todo_o_saldo_e_permitida(client, saldo):
    headers = {CABECALHO: CHAVE}

    resposta = client.post("/estoque/2/baixa", json={"quantity": 25}, headers=headers)

    assert resposta.status_code == 200
    assert resposta.json()["low_stock"] is True
    assert saldo(2) == 0


@pytest.mark.parametrize("operacao", ["baixa", "estorno"])
def test_produto_inexistente_retorna_404(client, operacao):
    resposta = client.post(
        f"/estoque/99/{operacao}", json={"quantity": 1}, headers={CABECALHO: CHAVE}
    )

    assert resposta.status_code == 404


@pytest.mark.parametrize("operacao", ["baixa", "estorno"])
@pytest.mark.parametrize("quantidade", [0, -3])
def test_quantidade_precisa_ser_positiva(client, saldo, operacao, quantidade):
    resposta = client.post(
        f"/estoque/1/{operacao}", json={"quantity": quantidade}, headers={CABECALHO: CHAVE}
    )

    assert resposta.status_code == 422
    assert saldo(1) == 40


def test_seed_nao_sobrescreve_um_banco_com_dados(saldo):
    """O seed roda a cada subida; num banco que já tem dados ele não mexe em nada."""
    import estoque_api.main as estoque_main
    from estoque_api.database import seed

    with estoque_main.SessionLocal() as db:
        db.execute(text("UPDATE estoque SET quantity = 7 WHERE product_id = 1"))
        db.commit()
        seed(db)

    assert saldo(1) == 7


def test_subida_cria_e_popula_o_banco(monkeypatch, tmp_path):
    """Disco efêmero do Render: com o banco vazio, o lifespan cria a tabela e o seed."""
    import estoque_api.main as estoque_main
    from estoque_api.database import get_db

    engine = create_engine(
        f"sqlite:///{tmp_path / 'vazio.db'}", connect_args={"check_same_thread": False}
    )
    factory = sessionmaker(bind=engine)

    def override_db():
        with factory() as db:
            yield db

    # banco novo e vazio, em vez do já semeado pela fixture
    monkeypatch.setattr(estoque_main, "engine", engine)
    monkeypatch.setattr(estoque_main, "SessionLocal", factory)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setenv("SERVICE_API_KEY", CHAVE)

    with TestClient(app) as client:
        itens = client.get("/estoque", headers={CABECALHO: CHAVE}).json()

    engine.dispose()
    assert [item["product_id"] for item in itens] == [1, 2, 3]
