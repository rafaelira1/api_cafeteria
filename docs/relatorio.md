# Relatório técnico: Cafeteria Integrada

**Projeto Final AV3 · Técnicas de Integração de Sistemas · Unifor · dezembro de 2026**
Equipe: Artur Nogueira Schmidt, Ygor Prado Chagas, Rafael Lira e Gabriel Alves.
Repositório: https://github.com/rafaelira1/api_cafeteria
Versão publicada: https://cafeteria-api-k9jm.onrender.com (página de teste em `/teste`, Swagger em `/docs`).

## 1. Objetivo

Evoluir a API da cafeteria da AV2 para uma solução integrada, atendendo aos requisitos do projeto final: integração entre sistemas próprios, integração com um sistema externo, troca de dados consistente e segura, autenticação e controle de acesso, repositório público e deploy externo.

No fluxo principal, o cliente faz login, escolhe um produto e pede **delivery informando só o CEP**. A BrasilAPI completa o endereço e define se entregamos e quanto custa; o Estoque confirma o saldo e dá baixa no ingrediente; se algo falhar no meio do caminho, o estoque é devolvido. A equipe (staff) acompanha pedidos e estoque, e o administrador gerencia o cardápio.

## 2. Requisitos e como foram atendidos

| Requisito | Como foi atendido |
| --- | --- |
| Pelo menos 2 sistemas próprios integrados | **Cafeteria API** e **Estoque API**: serviços e bancos separados (`cafeteria.db` e `estoque.db`), comunicação REST. |
| Pelo menos 1 sistema externo | **BrasilAPI (CEP v1)**: valida o endereço e define a taxa do pedido delivery. |
| Padrão de comunicação adequado | REST síncrono, JSON sobre HTTPS, timeout de 5 s e mapeamento de erros para códigos HTTP. |
| Troca de dados consistente | Baixa atômica no Estoque e estorno (compensação) se o pedido não for gravado. |
| Troca de dados segura | HTTPS, chave de serviço `X-Service-Key` entre as APIs e validação do CEP antes da chamada externa. |
| Autenticação de usuários | JWT assinado (HS256) em cookie HttpOnly, proteção CSRF, senhas com Argon2id e limite de tentativas no login. |
| Controle de acesso | Perfis `admin`, `staff` e `customer`, relidos do banco a cada requisição. |
| GitHub público | Monorepo com branches por frente de trabalho e pull requests. |
| Deploy externo | Render: dois web services, descritos em `render.yaml`. |
| README técnico | `README.md` na raiz: arquitetura, tecnologias, execução, endpoints e fluxos. |

## 3. Arquitetura

Três sistemas e duas integrações:

- **Navegador → Cafeteria API:** HTTPS, com cookie de sessão (JWT) e token CSRF nas escritas.
- **Cafeteria API → Estoque API:** REST/JSON com o cabeçalho `X-Service-Key`, timeout de 5 s.
- **Cafeteria API → BrasilAPI:** `GET https://brasilapi.com.br/api/cep/v1/{cep}`, timeout de 5 s e cache de 24 h.

| Sistema | Responsabilidade |
| --- | --- |
| Cafeteria API | Porta de entrada do usuário. Login, perfis e CSRF; produtos e pedidos; regras de delivery (área e taxa). Orquestra as chamadas aos outros dois sistemas. |
| Estoque API | Dono do saldo dos ingredientes. Baixa atômica (sem saldo negativo) e estorno. Não conversa com o usuário, só com a Cafeteria. Banco próprio. |
| BrasilAPI | API pública e sem autenticação. CEP → rua, bairro, cidade e UF. Usada só no pedido delivery. |

Tecnologias: Python 3.12, FastAPI, SQLAlchemy, SQLite, httpx, PyJWT, Argon2, pytest e Render.

## 4. Integrações

### 4.1 Cafeteria ↔ Estoque

O cliente do Estoque (`app/estoque.py`) é a única fronteira entre os dois sistemas: conhece o endereço do Estoque, envia a chave de serviço e traduz as respostas em erros da Cafeteria.

- `POST /estoque/{id}/baixa` desconta o saldo numa única instrução SQL, `UPDATE estoque SET quantity = quantity - :q WHERE product_id = :id AND quantity >= :q`. Sem linha afetada, a resposta é `409` (sem saldo) ou `404` (produto inexistente). Como não há consulta prévia ao saldo, dois pedidos simultâneos nunca deixam o saldo negativo.
- `POST /estoque/{id}/estorno` devolve ao saldo uma quantidade baixada antes.
- `GET /estoque` e `GET /estoque/{id}` alimentam o painel `GET /stock` e `GET /products/{id}/estoque` (staff e admin).

### 4.2 Cafeteria ↔ BrasilAPI

O módulo `app/cep.py` consulta a BrasilAPI e aplica as regras de entrega:

- Valida **8 dígitos** (com ou sem hífen) antes de chamar; nada de texto livre na URL externa.
- Entrega só em **Fortaleza-CE**.
- Taxa de **R$ 5,00** para Edson Queiroz, Cambeba, Água Fria, Sapiranga e Cidade dos Funcionários; **R$ 9,00** nos demais bairros (comparação sem acento e sem diferenciar maiúsculas).
- Cache em memória por 24 h (até 1000 CEPs); erros não entram no cache.
- Resposta sem cidade e UF é tratada como indisponibilidade.

### 4.3 Mapeamento de erros

| Situação | Resposta da Cafeteria |
| --- | --- |
| CEP com formato inválido | `422`, sem chamar a BrasilAPI |
| CEP inexistente (BrasilAPI `404`) | `422` "CEP não encontrado." |
| CEP fora de Fortaleza-CE | `422` "Fora da área de entrega" |
| BrasilAPI fora do ar, lenta ou com resposta inválida | `503`; só o delivery para, mesa e viagem seguem |
| Estoque sem saldo (`409`) | `409` "Estoque insuficiente" |
| Estoque fora do ar ou lento | `503` |
| Estoque recusou a chave (`401`/`403`) | `502`, erro de configuração, sem expor a chave |

**Por que REST síncrono?** O cliente precisa da resposta na hora (há estoque? quanto custa a entrega?); FastAPI e httpx já eram usados nos dois serviços; o timeout de 5 s impede que uma API lenta trave a Cafeteria; e os erros internos viram códigos HTTP claros, sem vazar detalhes.

## 5. Consistência dos dados

Cafeteria e Estoque têm bancos separados, então não existe transação única entre eles. A consistência vem de duas peças: a **baixa atômica** (seção 4.1) e a **compensação**.

Fluxo do `POST /orders` com delivery:

1. Valida login, perfil e CSRF (`401`/`403`), produto e disponibilidade (`404`/`409`).
2. Consulta o CEP na BrasilAPI e calcula a taxa (`422`/`503`).
3. Dá baixa no Estoque (`409` sem saldo, `503` fora do ar).
4. Grava o pedido, com endereço e taxa, no SQLite da Cafeteria.
5. Se a gravação falhar, chama `POST /estoque/{id}/estorno` e responde `500` ("o estoque foi devolvido").

A ordem é proposital: tudo que pode recusar o pedido sem efeito colateral vem **antes** da baixa, então um CEP inválido nunca mexe no estoque. Só a gravação do pedido pode exigir estorno. Se o próprio estorno falhar (Estoque fora do ar entre as duas chamadas), o caso é registrado em log (`ESTORNO FALHOU`) para ajuste manual.

## 6. Segurança

**Usuário → Cafeteria**

- Login gera JWT HS256 em cookie `HttpOnly`, `Secure` e `SameSite=Lax`, válido por 30 min.
- Escritas exigem CSRF (token com assinatura vinculado à sessão, no estilo *double-submit*) e `Origin` permitido.
- Senhas com Argon2id; limite de 5 tentativas de login por minuto.
- O perfil é relido do banco a cada requisição.

| Ação | Sem login | customer | staff | admin |
| --- | --- | --- | --- | --- |
| Ver cardápio | sim | sim | sim | sim |
| Consultar CEP e fazer pedido (inclusive delivery) | 401 | sim | sim | sim |
| Ver pedidos | 401 | só os seus | todos | todos |
| Mudar status do pedido | 401 | 403 | sim | sim |
| Ver estoque | 401 | 403 | sim | sim |
| Gerenciar produtos | 401 | 403 | 403 | sim |

**Cafeteria → Estoque**

- Todas as rotas do Estoque, exceto `/health`, `/`, `/docs` e `/openapi.json`, exigem `X-Service-Key`. Sem chave, vazia ou errada: `401`.
- A chave é comparada em tempo constante (`hmac.compare_digest`), tem pelo menos 32 caracteres e vem só de variável de ambiente (`SERVICE_API_KEY`, o mesmo valor nos dois serviços). Sem ela, nenhum dos dois serviços sobe.
- Em produção a Cafeteria exige `ESTOQUE_API_URL` em HTTPS, porque a chave viaja em cabeçalho. A chave nunca é registrada em log.
- O usuário nunca vê a chave: o navegador só conversa com a Cafeteria.

## 7. Endpoints principais

| Sistema | Endpoint | Acesso |
| --- | --- | --- |
| Cafeteria | `GET /delivery/cep/{cep}` | usuário logado |
| Cafeteria | `POST /orders` (com bloco `delivery` opcional) | logado + CSRF |
| Cafeteria | `GET /stock`, `GET /products/{id}/estoque` | staff, admin |
| Cafeteria | `GET /teste` (página HTML de teste) | público |
| Cafeteria | `/auth/*`, `/products`, `/orders` | como na AV2 |
| Estoque | `GET /estoque`, `GET /estoque/{id}` | `X-Service-Key` |
| Estoque | `POST /estoque/{id}/baixa`, `POST /estoque/{id}/estorno` | `X-Service-Key` |
| Estoque | `GET /health` | público |

Exemplo de pedido com delivery (resposta `201`, com café a R$ 5,00 e CEP do Meireles):

```json
{
  "customer_name": "Ana Souza", "payment_method": "Pix", "quantity": 2,
  "is_takeaway": true, "product_id": 1,
  "delivery": { "cep": "60160-230", "number": "500" }
}
```

A resposta traz `delivery_fee: 9.0`, `delivery_address: "Avenida Dom Luís - lado ímpar, 500, Meireles, Fortaleza-CE"` e `total_amount: 19.0`.

## 8. Deploy

Dois web services no Render, a partir do mesmo repositório (`render.yaml`):

- `cafeteria-api` (`uvicorn app.main:app`) com `AUTH_JWT_SECRET`, `AUTH_ALLOWED_ORIGINS`, `ESTOQUE_API_URL`, `SERVICE_API_KEY` e `AUTH_ENVIRONMENT=production`.
- `cafeteria-estoque` (`uvicorn estoque_api.main:app`) com `SERVICE_API_KEY` (mesmo valor) e `ESTOQUE_DATABASE_URL`.

O HTTPS é automático. No plano gratuito os serviços dormem após 15 min sem uso, e o disco é efêmero: o *seed* recria produtos, estoque e usuários de demonstração a cada subida. Passo a passo de publicação e variáveis: seção "Deploy no Render" do README.

## 9. Testes

A suíte tem **253 testes automatizados** (`python -m pytest`), sem uso de rede: o Estoque e a BrasilAPI são simulados. Cobrem autenticação, perfis e CSRF; chave de serviço (ausente, vazia, errada, divergente e fora do log); baixa atômica e estorno; regras de CEP, taxa e cache; e o pedido com delivery (taxa no total, CEP inválido sem tocar no estoque, BrasilAPI fora do ar, estoque insuficiente e estorno quando o pedido não é gravado).

Além disso, o roteiro da demonstração foi executado num navegador real contra as duas APIs rodando localmente, e os fluxos foram conferidos no ambiente publicado.

## 10. Demonstração (roteiro)

1. Pedido sem login: `401`.
2. Login como `customer`.
3. Consultar um CEP de Fortaleza: endereço e taxa.
4. CEP de outra cidade: fora da área de entrega.
5. Pedido delivery: `201` com endereço, taxa e total.
6. Login como `staff`: o estoque diminuiu.
7. Pedido maior que o saldo: `409`.
8. `curl` direto no Estoque sem a chave: `401`.

## 11. Limitações

- Plano gratuito do Render: os serviços dormem; acordar os dois (`/health`) antes de usar.
- SQLite em disco efêmero: os dados voltam ao *seed* a cada deploy.
- O estorno pode falhar se o Estoque cair entre as chamadas; o caso fica em log para ajuste manual (fila e retentativa estão fora do escopo).
- A chave de serviço compartilhada não expira; a rotação é manual, nos dois serviços.
- Dependência da BrasilAPI: se cair, só o delivery fica indisponível. Em alguns momentos ela devolve `404` para CEPs que existem, porque consulta outros serviços; nesse caso o pedido é recusado com `422`.
- O logout não revoga o JWT, que vale até expirar.

## 12. Divisão do trabalho

O trabalho foi dividido em frentes, cada uma em branch própria e integrada por pull request:

| Integrante | Contribuição |
| --- | --- |
| Rafael Lira | Autenticação (JWT, CSRF, Argon2, rate limit), Estoque em SQLite com baixa atômica e estorno, compensação no pedido |
| Ygor Prado | Filtros de listagem, bloqueio de pedido de produto indisponível, API de estoque e integração com produtos e pedidos, permissões por perfil |
| Artur Schmidt | Chave de serviço entre Cafeteria e Estoque, documentação de apresentação |
| Gabriel Alves | Novos campos e regras da AV1, deploy no Render e contas de demonstração, integração com a BrasilAPI, delivery no pedido, página `/teste`, README e relatório |
