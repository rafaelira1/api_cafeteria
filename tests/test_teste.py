from fastapi.testclient import TestClient

from app.main import app


def test_pagina_de_teste_e_publica_e_html():
    # Sem "with": não roda o lifespan, então não precisa de banco nem de configuração.
    client = TestClient(app, base_url="https://testserver")

    resposta = client.get("/teste")

    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/html")
    assert "Cafeteria – página de teste" in resposta.text


def test_pagina_tem_os_controles_da_demo():
    client = TestClient(app, base_url="https://testserver")

    html = client.get("/teste").text

    for controle in ("form-login", "carregar", "consultar-cep", "pedir", "ver-estoque", "saida"):
        assert f'id="{controle}"' in html
    # As chamadas usam os endpoints reais, com CSRF nas escritas.
    for trecho in ("/auth/login", "/auth/csrf", "/products", "/delivery/cep/", "/orders", "/stock"):
        assert trecho in html
    assert "X-CSRF-Token" in html


def test_pagina_nao_traz_credenciais_nem_segredos():
    client = TestClient(app, base_url="https://testserver")

    html = client.get("/teste").text.lower()

    assert "service_api_key" not in html
    assert "x-service-key" not in html
    assert 'type="password" value=' not in html
