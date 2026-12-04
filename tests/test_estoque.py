import secrets

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.auth.config import get_auth_settings
from app.database import Base, get_db
from app import estoque as cliente_estoque
from app.estoque import EstoqueSettings
from app.main import app
from app.models import Order, Product
from estoque_api.main import app as estoque_app


# Mesma chave nos dois lados: a Cafeteria a envia e o Estoque (mock abaixo) a confere.
CHAVE_DE_SERVICO = secrets.token_urlsafe(32)
# cabeçalhos de cada chamada que a Cafeteria fez ao Estoque, na ordem
cabecalhos_enviados: list[dict] = []


@pytest.fixture
def saldo(banco_do_estoque):
    """saldo(product_id): quantidade atual no banco temporário da Estoque API."""
    return banco_do_estoque


@pytest.fixture(autouse=True)
def banco_e_estoque(tmp_path, monkeypatch, banco_do_estoque):
    monkeypatch.setenv("AUTH_JWT_SECRET", secrets.token_urlsafe(48))
    monkeypatch.setenv("AUTH_ENVIRONMENT", "production")
    monkeypatch.setenv("AUTH_ALLOW_INSECURE_HTTP", "false")
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "https://testserver")
    monkeypatch.setenv("ESTOQUE_API_URL", "https://estoque")
    monkeypatch.setenv("SERVICE_API_KEY", CHAVE_DE_SERVICO)
    get_auth_settings.cache_clear()
    cabecalhos_enviados.clear()

    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'estoque.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(test_engine)
    factory = sessionmaker(bind=test_engine)
    with factory() as db:
        db.add_all(
            [
                Product(id=1, name="Café Expresso", category="Bebidas", price=5.0,
                        size="100ml", is_available=True, calories=5),
                Product(id=2, name="Pão de Queijo", category="Salgados", price=6.5,
                        size="Unidade", is_available=True, calories=180),
                Product(id=3, name="Fatia de Bolo", category="Doces", price=12.0,
                        size="Fatia", is_available=False, calories=420),
            ]
        )
        db.commit()

    def override_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db

    # as chamadas para o estoque caem direto na app do mock
    fake = TestClient(estoque_app)

    def request(method, url, **kwargs):
        kwargs.pop("timeout", None)
        cabecalhos_enviados.append(dict(kwargs.get("headers") or {}))
        return fake.request(method, url.replace("https://estoque", ""), **kwargs)

    monkeypatch.setattr(httpx, "request", request)
    yield factory
    app.dependency_overrides.pop(get_db, None)
    test_engine.dispose()
    get_auth_settings.cache_clear()


def test_produto_com_estoque():
    client = TestClient(app)
    response = client.get("/products/1/estoque")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Café Expresso"
    assert body["stock"]["quantity"] == 40
    assert body["can_sell"] is True


def test_chamada_ao_estoque_envia_a_chave_de_servico():
    client = TestClient(app)
    client.get("/products/1/estoque")

    assert cabecalhos_enviados == [{"X-Service-Key": CHAVE_DE_SERVICO}]


def test_produto_sem_estoque_nao_pode_vender():
    client = TestClient(app)
    body = client.get("/products/3/estoque").json()

    assert body["stock"]["quantity"] == 0
    assert body["can_sell"] is False


def test_produto_inexistente():
    client = TestClient(app)
    assert client.get("/products/99/estoque").status_code == 404


def test_pedido_desconta_estoque(saldo):
    client = TestClient(app)
    response = client.post(
        "/orders",
        json={
            "customer_name": "Teste",
            "table_number": 1,
            "payment_method": "Pix",
            "quantity": 5,
            "is_takeaway": False,
            "product_id": 1,
        },
    )

    assert response.status_code == 201
    assert saldo(1) == 35


def test_pedido_com_estoque_insuficiente(saldo):
    client = TestClient(app)
    response = client.post(
        "/orders",
        json={
            "customer_name": "Teste",
            "table_number": 1,
            "payment_method": "Pix",
            "quantity": 100,
            "is_takeaway": False,
            "product_id": 1,
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Estoque insuficiente para esse pedido."
    assert saldo(1) == 40
    # a baixa atômica decide sozinha: não há mais consulta prévia ao saldo
    assert len(cabecalhos_enviados) == 1


def test_estoque_fora_do_ar(monkeypatch):
    def falha(*args, **kwargs):
        raise httpx.ConnectError("caiu")

    monkeypatch.setattr(httpx, "request", falha)
    client = TestClient(app)
    assert client.get("/products/1/estoque").status_code == 503


# --- Falhas de contrato com o Estoque (frente B, item B4) -------------------------

PEDIDO = {
    "customer_name": "Teste",
    "table_number": 1,
    "payment_method": "Pix",
    "quantity": 1,
    "is_takeaway": False,
    "product_id": 1,
}


def test_chave_de_servico_divergente_vira_502_sem_vazar_a_chave(monkeypatch, caplog, saldo):
    # Cafeteria e Estoque leem o mesmo ambiente neste teste; a divergência é
    # injetada só do lado da Cafeteria, e a app do Estoque (servida pelo mock de
    # httpx) a recusa com 401, como faria em produção.
    chave_errada = secrets.token_urlsafe(32)
    monkeypatch.setattr(
        cliente_estoque,
        "get_estoque_settings",
        lambda: EstoqueSettings(base_url="https://estoque", service_key=chave_errada),
    )
    client = TestClient(app)

    with caplog.at_level("ERROR"):
        consulta = client.get("/products/1/estoque")
        pedido = client.post("/orders", json=PEDIDO)

    assert consulta.status_code == 502
    assert pedido.status_code == 502
    assert pedido.json()["detail"] == "Erro de configuração na integração com o estoque."
    assert saldo(1) == 40  # o pedido falhou antes de qualquer baixa
    assert "recusou a chave de serviço" in caplog.text
    assert chave_errada not in caplog.text
    assert CHAVE_DE_SERVICO not in caplog.text


@pytest.mark.parametrize("codigo", [401, 403])
def test_estoque_recusando_a_chave_vira_502(monkeypatch, codigo):
    # Simula a resposta do Estoque sem depender do mock: só o status importa aqui.
    monkeypatch.setattr(httpx, "request", lambda *a, **k: httpx.Response(codigo))
    client = TestClient(app)

    response = client.get("/products/1/estoque")

    assert response.status_code == 502
    assert response.json()["detail"] == "Erro de configuração na integração com o estoque."


def test_estoque_com_json_invalido_vira_502(monkeypatch, caplog):
    monkeypatch.setattr(
        httpx, "request", lambda *a, **k: httpx.Response(200, content=b"<html>nao e json")
    )
    client = TestClient(app)

    with caplog.at_level("ERROR"):
        response = client.get("/products/1/estoque")

    assert response.status_code == 502
    assert "JSON inválido" in caplog.text


# --- Consistência: baixa + gravação do pedido + estorno ---------------------------


class SessaoQueNaoGrava(Session):
    """Sessão da Cafeteria cujo commit sempre falha, como um disco cheio ou banco travado."""

    def commit(self):
        raise OperationalError("INSERT INTO orders ...", {}, Exception("database is locked"))


def cafeteria_sem_gravar(banco_e_estoque):
    """Troca o banco da Cafeteria por um que falha no commit; devolve a fábrica original."""
    factory = banco_e_estoque
    falha = sessionmaker(bind=factory.kw["bind"], class_=SessaoQueNaoGrava)

    def override_db():
        with falha() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    return factory


def contar_pedidos(factory) -> int:
    with factory() as db:
        return db.scalar(select(func.count()).select_from(Order))


def test_pedido_nao_salvo_devolve_o_estoque(banco_e_estoque, saldo, caplog):
    factory = cafeteria_sem_gravar(banco_e_estoque)
    client = TestClient(app)

    with caplog.at_level("ERROR"):
        response = client.post("/orders", json={**PEDIDO, "quantity": 5})

    assert response.status_code == 500
    assert response.json()["detail"] == (
        "Não foi possível registrar o pedido; o estoque foi devolvido."
    )
    assert saldo(1) == 40  # baixou 5 e o estorno devolveu os 5
    assert contar_pedidos(factory) == 0
    # baixa e depois estorno, os dois com a chave de serviço
    assert cabecalhos_enviados == [{"X-Service-Key": CHAVE_DE_SERVICO}] * 2
    assert CHAVE_DE_SERVICO not in caplog.text


def test_estorno_que_falha_fica_registrado_para_ajuste_manual(
    banco_e_estoque, saldo, monkeypatch, caplog
):
    cafeteria_sem_gravar(banco_e_estoque)
    request_do_mock = httpx.request

    def estoque_cai_antes_do_estorno(method, url, **kwargs):
        if url.endswith("/estorno"):
            raise httpx.ConnectError("caiu entre a baixa e o estorno")
        return request_do_mock(method, url, **kwargs)

    monkeypatch.setattr(httpx, "request", estoque_cai_antes_do_estorno)
    client = TestClient(app)

    with caplog.at_level("ERROR"):
        response = client.post("/orders", json={**PEDIDO, "quantity": 5})

    assert response.status_code == 500
    assert response.json()["detail"] == "Não foi possível registrar o pedido."
    # limitação conhecida (seção 13 do documento): o saldo fica baixado e o log avisa
    assert saldo(1) == 35
    assert "ESTORNO FALHOU: produto 1, quantidade 5" in caplog.text
    assert CHAVE_DE_SERVICO not in caplog.text


# --- Painel GET /stock --------------------------------------------------------------


def test_painel_de_estoque_lista_todos_os_produtos():
    client = TestClient(app)
    response = client.get("/stock")

    assert response.status_code == 200
    assert response.json() == [
        {"product_id": 1, "name": "Café Expresso", "ingredient": "Grãos de café",
         "quantity": 40, "unit": "doses", "low_stock": False},
        {"product_id": 2, "name": "Pão de Queijo", "ingredient": "Massa de pão de queijo",
         "quantity": 25, "unit": "unidades", "low_stock": False},
        {"product_id": 3, "name": "Fatia de Bolo", "ingredient": "Massa de bolo de chocolate",
         "quantity": 0, "unit": "fatias", "low_stock": True},
    ]


def test_painel_de_estoque_mostra_o_saldo_depois_do_pedido():
    client = TestClient(app)
    client.post("/orders", json={**PEDIDO, "quantity": 5})

    painel = client.get("/stock").json()

    assert painel[0]["quantity"] == 35


def test_painel_de_estoque_sem_integracao_retorna_503(monkeypatch):
    monkeypatch.setattr(cliente_estoque, "get_estoque_settings", lambda: None)
    client = TestClient(app)

    assert client.get("/stock").status_code == 503


def test_painel_de_estoque_com_estoque_fora_do_ar_retorna_503(monkeypatch):
    def falha(*args, **kwargs):
        raise httpx.ConnectError("caiu")

    monkeypatch.setattr(httpx, "request", falha)
    client = TestClient(app)

    assert client.get("/stock").status_code == 503


# --- Pedido com delivery: BrasilAPI + Estoque ---------------------------------------

from app import cep as cep_service  # noqa: E402
from app import database  # noqa: E402

UNIFOR = {
    "cep": "60811905", "state": "CE", "city": "Fortaleza",
    "neighborhood": "Edson Queiroz", "street": "Avenida Washington Soares 1321",
}
MEIRELES = {
    "cep": "60160230", "state": "CE", "city": "Fortaleza",
    "neighborhood": "Meireles", "street": "Avenida Dom Luís",
}
SAO_PAULO = {
    "cep": "01310100", "state": "SP", "city": "São Paulo",
    "neighborhood": "Bela Vista", "street": "Avenida Paulista",
}
PEDIDO_DELIVERY = {
    "customer_name": "Ana",
    "payment_method": "Pix",
    "quantity": 2,
    "is_takeaway": True,
    "product_id": 1,
    "delivery": {"cep": "60811-905", "number": "1321"},
}


@pytest.fixture
def brasilapi(monkeypatch):
    """BrasilAPI simulada: devolve o que o teste pedir e registra as chamadas."""
    estado = {"resposta": httpx.Response(200, json=UNIFOR), "erro": None, "chamadas": []}

    def get(url, timeout):
        estado["chamadas"].append(url)
        if estado["erro"]:
            raise estado["erro"]
        return estado["resposta"]

    monkeypatch.setattr(cep_service.httpx, "get", get)
    cep_service.limpar_cache()
    yield estado
    cep_service.limpar_cache()


def test_pedido_delivery_soma_a_taxa_e_guarda_o_endereco(brasilapi, saldo, banco_e_estoque):
    client = TestClient(app)

    response = client.post("/orders", json=PEDIDO_DELIVERY)

    assert response.status_code == 201
    body = response.json()
    assert body["delivery_fee"] == 5.0
    assert body["total_amount"] == 15.0  # 2 x R$ 5,00 + taxa de R$ 5,00
    assert body["table_number"] is None
    assert body["is_takeaway"] is True
    assert body["delivery_address"] == (
        "Avenida Washington Soares 1321, 1321, Edson Queiroz, Fortaleza-CE"
    )
    assert saldo(1) == 38
    with banco_e_estoque() as db:
        pedido = db.get(Order, body["id"])
        assert (pedido.delivery_cep, pedido.delivery_number) == ("60811905", "1321")
        assert pedido.table_number == 0


def test_pedido_delivery_em_bairro_distante_paga_9(brasilapi):
    brasilapi["resposta"] = httpx.Response(200, json=MEIRELES)
    client = TestClient(app)

    body = client.post("/orders", json=PEDIDO_DELIVERY).json()

    assert body["delivery_fee"] == 9.0
    assert body["total_amount"] == 19.0


def test_delivery_forca_pedido_para_viagem(brasilapi):
    client = TestClient(app)

    body = client.post("/orders", json={**PEDIDO_DELIVERY, "is_takeaway": False}).json()

    assert body["is_takeaway"] is True


@pytest.mark.parametrize("cep_invalido", ["123", "abcdefgh", "60811905/../x"])
def test_cep_invalido_nao_chama_brasilapi_nem_estoque(brasilapi, saldo, cep_invalido):
    client = TestClient(app)
    pedido = {**PEDIDO_DELIVERY, "delivery": {"cep": cep_invalido, "number": "1"}}

    response = client.post("/orders", json=pedido)

    assert response.status_code == 422
    assert brasilapi["chamadas"] == []
    assert cabecalhos_enviados == []
    assert saldo(1) == 40


def test_cep_fora_da_area_nao_mexe_no_estoque(brasilapi, saldo):
    brasilapi["resposta"] = httpx.Response(200, json=SAO_PAULO)
    client = TestClient(app)

    response = client.post("/orders", json=PEDIDO_DELIVERY)

    assert response.status_code == 422
    assert "Fora da área de entrega" in response.json()["detail"]
    assert cabecalhos_enviados == []
    assert saldo(1) == 40


def test_cep_inexistente_nao_mexe_no_estoque(brasilapi, saldo):
    brasilapi["resposta"] = httpx.Response(404, json={"message": "nao achei"})
    client = TestClient(app)

    response = client.post("/orders", json=PEDIDO_DELIVERY)

    assert response.status_code == 422
    assert response.json()["detail"] == "CEP não encontrado."
    assert saldo(1) == 40


def test_brasilapi_fora_do_ar_vira_503_sem_mexer_no_estoque(brasilapi, saldo):
    brasilapi["erro"] = httpx.ConnectTimeout("lenta")
    client = TestClient(app)

    response = client.post("/orders", json=PEDIDO_DELIVERY)

    assert response.status_code == 503
    assert cabecalhos_enviados == []
    assert saldo(1) == 40


def test_pedido_de_mesa_nao_consulta_cep(brasilapi, saldo):
    brasilapi["erro"] = httpx.ConnectTimeout("lenta")  # se chamasse, daria 503
    client = TestClient(app)

    response = client.post("/orders", json={**PEDIDO, "table_number": 4})

    assert response.status_code == 201
    body = response.json()
    assert body["table_number"] == 4
    assert body["delivery_fee"] is None and body["delivery_address"] is None
    assert body["total_amount"] == 5.0
    assert brasilapi["chamadas"] == []


def test_pedido_sem_mesa_e_sem_delivery_e_recusado(brasilapi, saldo):
    client = TestClient(app)
    pedido = {k: v for k, v in PEDIDO.items() if k != "table_number"}

    response = client.post("/orders", json=pedido)

    assert response.status_code == 422
    assert saldo(1) == 40


def test_delivery_sem_estoque_suficiente_vira_409(brasilapi, saldo):
    client = TestClient(app)

    response = client.post("/orders", json={**PEDIDO_DELIVERY, "quantity": 100})

    assert response.status_code == 409
    assert saldo(1) == 40


def test_delivery_cujo_pedido_nao_salva_devolve_o_estoque(brasilapi, saldo, monkeypatch):
    def falha(db, order):
        raise OperationalError("INSERT INTO orders ...", {}, Exception("database is locked"))

    monkeypatch.setattr("app.routers.orders.salvar_pedido", falha)
    client = TestClient(app, raise_server_exceptions=False)

    response = client.post("/orders", json=PEDIDO_DELIVERY)

    assert response.status_code == 500
    assert saldo(1) == 40  # baixou 2 e o estorno devolveu


def test_listar_e_editar_mantem_a_taxa_no_total(brasilapi):
    client = TestClient(app)
    pedido_id = client.post("/orders", json=PEDIDO_DELIVERY).json()["id"]

    lido = client.get(f"/orders/{pedido_id}").json()
    assert lido["delivery_fee"] == 5.0 and lido["table_number"] is None

    editado = client.patch(f"/orders/{pedido_id}", json={"quantity": 3}).json()
    assert editado["total_amount"] == 20.0  # 3 x R$ 5,00 + taxa de R$ 5,00


def test_migracao_acrescenta_colunas_de_entrega_em_banco_antigo(tmp_path, monkeypatch):
    from sqlalchemy import inspect, text

    antigo = create_engine(f"sqlite:///{tmp_path / 'antigo.db'}")
    with antigo.begin() as conexao:
        conexao.execute(text("CREATE TABLE orders (id INTEGER PRIMARY KEY, table_number INTEGER)"))
    monkeypatch.setattr(database, "engine", antigo)

    database.migrate_order_delivery()
    database.migrate_order_delivery()  # rodar de novo não pode falhar

    nomes = {c["name"] for c in inspect(antigo).get_columns("orders")}
    assert {"delivery_cep", "delivery_number", "delivery_address", "delivery_fee"} <= nomes
    antigo.dispose()
