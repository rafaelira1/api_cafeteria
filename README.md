# Cafeteria Integrada

Solução integrada para uma cafeteria (Projeto Final AV3 de Técnicas de Integração de Sistemas, Unifor). Reúne **dois sistemas próprios**, a Cafeteria API e a Estoque API, e **um sistema externo**, a BrasilAPI (CEP). O cliente faz login, escolhe um produto e pede delivery informando só o CEP: a BrasilAPI completa o endereço e define se entregamos e quanto custa, e o Estoque confirma o saldo e dá baixa. Se algo falhar no meio do caminho, o estoque é devolvido.

Versão publicada: [Cafeteria API](https://cafeteria-api-k9jm.onrender.com), [página de teste](https://cafeteria-api-k9jm.onrender.com/teste), [Swagger](https://cafeteria-api-k9jm.onrender.com/docs) e [Estoque API](https://cafeteria-estoque.onrender.com). Relatório técnico em [docs/relatorio.md](docs/relatorio.md); a documentação da etapa de autenticação (AV2) está em [Apresentação](Apresentacao/READMEAp.md).

## Arquitetura

```mermaid
flowchart LR
    nav["Navegador<br/>/teste e /docs"]
    subgraph render["Render: 2 web services, HTTPS automático"]
        caf["Cafeteria API<br/>FastAPI · SQLite cafeteria.db<br/>login, produtos, pedidos, delivery"]
        est["Estoque API<br/>FastAPI · SQLite estoque.db<br/>saldo, baixa atômica, estorno"]
    end
    br["BrasilAPI · CEP v1<br/>sistema externo, público"]
    nav -->|"HTTPS · cookie JWT + CSRF"| caf
    caf -->|"REST/JSON · X-Service-Key · timeout 5 s"| est
    caf -->|"GET /api/cep/v1/{cep} · timeout 5 s · cache 24 h"| br
```

| Sistema | Tipo | Responsabilidade |
| --- | --- | --- |
| Cafeteria API (`app/`) | Próprio | Porta de entrada do usuário: login, perfis, CSRF, produtos, pedidos e regras de delivery. **Orquestra** as chamadas aos outros dois. |
| Estoque API (`estoque_api/`) | Próprio | Dono do saldo dos ingredientes, com banco próprio. Baixa atômica (nunca fica negativo) e estorno. Só aceita chamadas com `X-Service-Key`; não fala com o usuário. |
| BrasilAPI CEP | Externo | CEP → rua, bairro, cidade e UF. Usada só no pedido delivery; se cair, só o delivery para. |

Padrão de comunicação: **REST síncrono, JSON sobre HTTPS**, porque o cliente precisa da resposta na hora (tem estoque? quanto custa a entrega?). Todo timeout é de 5 s, e os erros das integrações viram códigos HTTP previsíveis (tabela em [Delivery com CEP](#delivery-com-cep-brasilapi)).

### Fluxo do pedido delivery

```mermaid
sequenceDiagram
    actor C as Cliente
    participant A as Cafeteria API
    participant B as BrasilAPI
    participant E as Estoque API
    C->>A: POST /orders (cookie JWT + X-CSRF-Token, delivery: cep e número)
    A->>A: valida login, perfil, CSRF (401/403) e produto (404/409)
    A->>B: GET /api/cep/v1/{cep}
    B-->>A: rua, bairro, cidade, UF
    A->>A: Fortaleza-CE? taxa pelo bairro (422 se não)
    A->>E: POST /estoque/{id}/baixa + X-Service-Key
    E-->>A: 200 saldo novo, ou 409 sem saldo
    A->>A: grava o pedido (endereço e taxa); se falhar, POST /estorno
    A-->>C: 201 Created (pedido, endereço, taxa e total)
```

A ordem é proposital: tudo que pode recusar o pedido sem efeito colateral (login, CSRF, produto, CEP) vem **antes** da baixa no estoque. Assim, a única falha que exige compensação é a gravação do pedido.

## Tecnologias

- Python 3.12, definido em `.python-version`
- FastAPI
- SQLAlchemy
- SQLite
- Uvicorn
- httpx (chamadas ao Estoque e à BrasilAPI)
- PyJWT e Argon2 (autenticação)
- BrasilAPI (CEP) como sistema externo
- Render (deploy) e pytest (testes)

A autenticação utiliza JWT em cookie HttpOnly. O cardápio (`GET /products`) é público e o resto exige login, com permissões por perfil (veja a seção Permissões).

## Armazenamento local

Os dados são armazenados no arquivo `cafeteria.db`, criado automaticamente na raiz do projeto na primeira execução. Ao encerrar e iniciar a API novamente, os dados cadastrados continuam salvos.

O banco recebe automaticamente três produtos e três pedidos quando está vazio. Para recomeçar com os dados iniciais, encerre a API, apague `cafeteria.db` e inicie a aplicação novamente.

## Estrutura do projeto

```text
cafeteria-api/
├── app/                          # Cafeteria API
│   ├── auth/                     # JWT, CSRF, Argon2, rate limit, perfis
│   ├── routers/
│   │   ├── auth.py               # /auth/*
│   │   ├── delivery.py           # GET /delivery/cep/{cep}
│   │   ├── orders.py             # /orders (com delivery, baixa e estorno)
│   │   ├── products.py           # /products
│   │   ├── stock.py              # /stock e /products/{id}/estoque
│   │   └── teste.py              # GET /teste (página HTML)
│   ├── static/teste.html         # página de teste da demonstração
│   ├── cep.py                    # cliente da BrasilAPI, cache, área e taxa
│   ├── estoque.py                # cliente do Estoque (X-Service-Key, erros)
│   ├── bootstrap_demo_users.py
│   ├── create_demo_users.py
│   ├── database.py               # engine e migrações leves
│   ├── main.py
│   ├── models.py
│   ├── schemas.py
│   └── seed.py
├── estoque_api/                  # Estoque API
│   ├── database.py               # SQLite do estoque e seed
│   ├── main.py                   # saldo, baixa atômica, estorno
│   ├── requirements.txt
│   └── seguranca.py              # validação do X-Service-Key
├── docs/relatorio.md             # relatório técnico
├── tests/                        # pytest
├── .env.example
├── render.yaml                   # Blueprint do Render (2 web services)
├── requirements.txt
├── requirements-dev.txt
├── run.bat
└── run.sh
```

## Como executar no Windows

Abra o terminal na pasta do projeto e execute:

```powershell
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; from dotenv import set_key; set_key('.env', 'AUTH_JWT_SECRET', secrets.token_urlsafe(48))"
python -c "import secrets; from dotenv import set_key; set_key('.env', 'SERVICE_API_KEY', secrets.token_urlsafe(32))"
python -m uvicorn app.main:app --reload --env-file .env
```

Copie e gere as chaves (`AUTH_JWT_SECRET` e `SERVICE_API_KEY`) somente na primeira configuração. Preserve um `.env` existente. Os scripts `run.bat` e `run.sh` exigem que as variáveis já estejam exportadas no ambiente; os comandos acima carregam o arquivo explicitamente.

## Como executar no Linux ou macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; from dotenv import set_key; set_key('.env', 'AUTH_JWT_SECRET', secrets.token_urlsafe(48))"
python -c "import secrets; from dotenv import set_key; set_key('.env', 'SERVICE_API_KEY', secrets.token_urlsafe(32))"
python -m uvicorn app.main:app --reload --env-file .env
```

Depois que o servidor iniciar, acesse:

- API: `http://127.0.0.1:8000`
- Swagger UI: `http://127.0.0.1:8000/docs`
- Documentação ReDoc: `http://127.0.0.1:8000/redoc`

O Swagger permite testar os CRUDs diretamente pelo navegador. Para o fluxo com cookies e CSRF, use os exemplos de autenticação abaixo.

## Recursos e campos

### Product (`/products`)

| Campo | Tipo | Descrição |
| --- | --- | --- |
| `description` | String ou null | Descrição opcional do produto, com até 1.000 caracteres (somente Product) |
| `id` | Integer | Identificador gerado automaticamente |
| `name` | String | Nome do produto |
| `category` | String | Categoria do item |
| `price` | Float | Preço de venda, maior que zero |
| `size` | String | Tamanho ou unidade do produto |
| `is_available` | Boolean | Indica se está disponível |
| `calories` | Integer | Calorias estimadas, igual ou maior que zero |

### Order (`/orders`)

| Campo | Tipo | Descrição |
| --- | --- | --- |
| `id` | Integer | Identificador gerado automaticamente |
| `customer_name` | String | Nome do cliente |
| `table_number` | Integer ou null | Número da mesa, maior que zero. Obrigatório, exceto em pedido de delivery (volta `null`) |
| `payment_method` | String | Forma de pagamento |
| `total_amount` | Float | Calculado automaticamente: preço do produto vezes a quantidade, mais a taxa de entrega quando há delivery |
| `quantity` | Integer | Quantidade do produto, maior que zero |
| `status` | String | Estado do pedido: `pending`, `preparing`, `ready`, `delivered` ou `cancelled` |
| `is_takeaway` | Boolean | Indica se o pedido é para viagem |
| `product_id` | Integer | Identificador de um produto existente |
| `delivery_fee` | Float ou null | Taxa de entrega (R$ 5,00 ou R$ 9,00); `null` sem delivery |
| `delivery_address` | String ou null | Endereço de entrega montado a partir do CEP; `null` sem delivery |

Um produto pode estar relacionado a vários pedidos. Um pedido referencia exatamente um produto por meio de `product_id`.

## Endpoints

| Método | Rota | Ação | Sucesso |
| --- | --- | --- | --- |
| `GET` | `/products` | Listar todos os produtos | `200 OK` |
| `GET` | `/products/{id}` | Mostrar um produto | `200 OK` |
| `GET` | `/products/{id}/estoque` | Consultar produto e estoque externo, como staff ou admin | `200 OK` |
| `GET` | `/stock` | Painel de estoque de todos os produtos, como staff ou admin | `200 OK` |
| `POST` | `/products` | Criar um produto | `201 Created` |
| `PUT` | `/products/{id}` | Substituir todos os dados de um produto | `200 OK` |
| `PATCH` | `/products/{id}` | Editar campos específicos de um produto | `200 OK` |
| `DELETE` | `/products/{id}` | Apagar um produto | `204 No Content` |
| `GET` | `/orders` | Listar os pedidos permitidos ao perfil | `200 OK` |
| `GET` | `/orders/{id}` | Mostrar um pedido | `200 OK` |
| `POST` | `/orders` | Criar um pedido, de mesa ou com bloco `delivery` | `201 Created` |
| `GET` | `/delivery/cep/{cep}` | Consultar CEP: endereço e taxa de entrega, como usuário logado | `200 OK` |
| `GET` | `/teste` | Página HTML de teste da demonstração, pública | `200 OK` |
| `PUT` | `/orders/{id}` | Substituir todos os dados de um pedido | `200 OK` |
| `PATCH` | `/orders/{id}` | Editar campos específicos de um pedido | `200 OK` |
| `DELETE` | `/orders/{id}` | Apagar um pedido | `204 No Content` |
| `GET` | `/health` | Verificar se a API está ativa | `200 OK` |

Possíveis respostas de erro:

- `401 Unauthorized`: sem login.
- `403 Forbidden`: perfil sem permissão ou CSRF inválido.
- `404 Not Found`: produto ou pedido inexistente.
- `409 Conflict`: tentativa de apagar um produto que possui pedidos vinculados, ou pedido com estoque insuficiente.
- `500 Internal Server Error`: pedido não gravado depois da baixa no estoque; a quantidade é devolvida por estorno (ver [Consistência entre cafeteria e estoque](#consistência-entre-cafeteria-e-estoque)).
- `502 Bad Gateway` / `503 Service Unavailable`: falha de configuração ou indisponibilidade da API de estoque; `503` também quando a BrasilAPI está fora do ar (só o delivery é afetado).
- `422 Unprocessable Entity`: corpo JSON ausente, incompleto ou com valores inválidos; também CEP inválido, inexistente ou fora da área de entrega.

## Permissões

Existem três perfis: `admin`, `staff` (funcionário) e `customer` (cliente). Quem se cadastra pela API sempre vira `customer`. As contas de demonstração dos três perfis podem ser criadas pelo comando `create_demo_users` ou automaticamente na inicialização, com `DEMO_USERS_ENABLED=true` e as credenciais configuradas no ambiente.

| Rota | Sem login | customer | staff | admin |
| --- | --- | --- | --- | --- |
| `GET /products` e `GET /products/{id}` | sim | sim | sim | sim |
| `POST`, `PUT`, `PATCH`, `DELETE /products` | 401 | 403 | 403 | sim |
| `GET /products/{id}/estoque` | 401 | 403 | sim | sim |
| `GET /orders` | 401 | só os dele | todos | todos |
| `GET /orders/{id}` | 401 | só se for dele (senão 403) | sim | sim |
| `POST /orders` | 401 | sim | sim | sim |
| `PATCH /orders/{id}` | 401 | 403 | sim | sim |
| `PUT` e `DELETE /orders/{id}` | 401 | 403 | 403 | sim |

Regras:

- O pedido guarda quem o criou (`user_id`). Pedidos do seed ficam sem dono, então só staff e admin enxergam.
- As rotas que alteram dados (`POST`, `PUT`, `PATCH`, `DELETE`) também exigem o CSRF, igual ao login: cabeçalhos `Origin` e `X-CSRF-Token` mais o cookie.
- Ordem das verificações: primeiro o login (401), depois o perfil (403) e por último o CSRF (403).
- O perfil é lido do banco a cada requisição, então mudar o perfil de um usuário vale na hora.
- Ao subir a API em um banco que já existe, a coluna `user_id` é adicionada na tabela de pedidos sem apagar nada.

Exemplo de erros (depois de logar como `customer`, com `$JAR` e `$CSRF` do exemplo de autenticação):

```bash
# sem cookie: 401
curl -i http://127.0.0.1:8000/orders

# cliente tentando apagar produto: 403
curl -i -b "$JAR" -X DELETE http://127.0.0.1:8000/products/1   -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF"

# cliente criando pedido: 201
curl -i -b "$JAR" -X POST http://127.0.0.1:8000/orders   -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF" -H "Content-Type: application/json"   -d '{"customer_name":"Ana","table_number":3,"payment_method":"Pix","quantity":1,"is_takeaway":false,"product_id":1}'
```

Os exemplos de curl da seção Exemplos de uso mostram só o corpo das requisições. As que alteram dados precisam do login e do CSRF como acima.

## Exemplos de uso

### Listar produtos

```bash
curl http://127.0.0.1:8000/products
```

### Mostrar um produto

```bash
curl http://127.0.0.1:8000/products/1
```

### Criar um produto

```bash
curl -X POST http://127.0.0.1:8000/products \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Cappuccino",
    "description": "Café com leite vaporizado e espuma cremosa.",
    "category": "Bebidas",
    "price": 9.5,
    "size": "250ml",
    "is_available": true,
    "calories": 120
  }'
```

### Editar parcialmente um produto

```bash
curl -X PATCH http://127.0.0.1:8000/products/4 \
  -H "Content-Type: application/json" \
  -d '{"price": 10.0, "is_available": false}'
```

### Substituir um produto

```bash
curl -X PUT http://127.0.0.1:8000/products/4 \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Cappuccino Grande",
    "category": "Bebidas",
    "price": 12.0,
    "size": "350ml",
    "is_available": true,
    "calories": 170
  }'
```

### Apagar um produto

```bash
curl -X DELETE http://127.0.0.1:8000/products/4
```

Um produto que tenha pedidos vinculados não pode ser apagado. Primeiro apague ou altere os pedidos relacionados.

### Listar pedidos

```bash
curl http://127.0.0.1:8000/orders
```

### Mostrar um pedido

```bash
curl http://127.0.0.1:8000/orders/1
```

### Criar um pedido

```bash
curl -X POST http://127.0.0.1:8000/orders \
  -H "Content-Type: application/json" \
  -d '{
    "customer_name": "Daniel Rocha",
    "table_number": 5,
    "payment_method": "Pix",
    "quantity": 2,
    "status": "pending",
    "is_takeaway": false,
    "product_id": 1
  }'
```

O valor de `product_id` precisa corresponder a um produto já cadastrado. O campo `total_amount` não deve ser enviado: a API calcula o valor usando o preço atual do produto multiplicado por `quantity`.

### Editar parcialmente um pedido

```bash
curl -X PATCH http://127.0.0.1:8000/orders/4 \
  -H "Content-Type: application/json" \
  -d '{"payment_method": "Cartão", "quantity": 3, "status": "preparing", "is_takeaway": true}'
```

### Substituir um pedido

```bash
curl -X PUT http://127.0.0.1:8000/orders/4 \
  -H "Content-Type: application/json" \
  -d '{
    "customer_name": "Daniel Rocha",
    "table_number": 8,
    "payment_method": "Cartão",
    "quantity": 2,
    "status": "ready",
    "is_takeaway": true,
    "product_id": 2
  }'
```

### Apagar um pedido

```bash
curl -X DELETE http://127.0.0.1:8000/orders/4
```

## Testes automatizados

Instale as dependências de desenvolvimento e execute os testes:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -v
```

A suíte tem **253 testes**. Eles usam bancos SQLite temporários, validam os dois CRUDs, os registros iniciais, os erros e as regras de validação, e simulam o Estoque e a BrasilAPI (nenhum teste usa a rede): chave de serviço, baixa e estorno, regras de CEP, taxa, cache e pedido com delivery.

Os testes de autenticação configuram chaves temporárias e bancos isolados, sem exigir segredos reais no `.env`.

## Autenticação

### Configuração

Execute os comandos de instalação e configuração acima na pasta que contém `app/`. O arquivo `.env.example` habilita HTTP **somente para desenvolvimento local**, de forma explícita. Não contém chave de assinatura: gere uma chave aleatória conforme os comandos acima. Para gerar uma chave separadamente, use `python -c "import secrets; print(secrets.token_urlsafe(48))"` e configure o resultado em `AUTH_JWT_SECRET`.

| Variável | Configuração |
| --- | --- |
| `AUTH_JWT_SECRET` | Obrigatória. Chave aleatória em base64url, com pelo menos 32 bytes decodificados; sem valor padrão. Não compartilhe nem versione o `.env`. |
| `AUTH_ENVIRONMENT` | `production` por padrão; `development` permite a opção local abaixo. |
| `AUTH_ALLOW_INSECURE_HTTP` | `false` por padrão. `true` exige `development` e limita HTTP a `localhost`, `127.0.0.1` ou `::1`. |
| `AUTH_ALLOWED_ORIGINS` | Obrigatória. Origens completas, separadas por vírgula, com esquema e porta quando utilizada, sem caminhos ou curingas. Exemplo local: `http://127.0.0.1:8000,http://localhost:8000`. |
| `AUTH_TOKEN_TTL_MINUTES` | `30` por padrão; aceita de `1` a `60`. |
| `AUTH_LOGIN_MAX_ATTEMPTS` | `5` tentativas por IP por janela, por padrão. |
| `AUTH_LOGIN_WINDOW_SECONDS` | Janela de `60` segundos por padrão. |
| `DATABASE_URL` | Opcional; utiliza o SQLite existente em `sqlite:///./cafeteria.db` por padrão. |
| `ESTOQUE_API_URL` | URL base da API de estoque. Em `development`, vazia desliga a integração. Em produção é obrigatória e deve ser HTTPS; sem ela a cafeteria não inicia. |
| `SERVICE_API_KEY` | Chave compartilhada entre a cafeteria e o estoque, enviada no cabeçalho `X-Service-Key`. Obrigatória no estoque e, na cafeteria, sempre que `ESTOQUE_API_URL` estiver preenchida. Mínimo de 32 caracteres ASCII, sem espaços; use o **mesmo valor** nos dois serviços. Gere com `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Nunca versione nem registre em log. |
| `DEMO_USERS_ENABLED` | `false` por padrão. Com `true`, habilita o bootstrap dos usuários de demonstração na inicialização. |
| `DEMO_ADMIN_EMAIL` | Email da conta admin de demonstração; obrigatório quando o bootstrap está habilitado. |
| `DEMO_ADMIN_PASSWORD` | Senha da conta admin de demonstração, com 12 a 128 caracteres. |
| `DEMO_STAFF_EMAIL` | Email da conta staff de demonstração; obrigatório quando o bootstrap está habilitado. |
| `DEMO_STAFF_PASSWORD` | Senha da conta staff de demonstração, com 12 a 128 caracteres. |
| `DEMO_CUSTOMER_EMAIL` | Email da conta customer de demonstração; obrigatório quando o bootstrap está habilitado. |
| `DEMO_CUSTOMER_PASSWORD` | Senha da conta customer de demonstração, com 12 a 128 caracteres. |

Para HTTPS, use `AUTH_ENVIRONMENT=production`, `AUTH_ALLOW_INSECURE_HTTP=false` e origens explícitas com `https://`. O cookie é `Secure` por padrão; HTTP local exige as duas opções de desenvolvimento. A configuração inválida ou a ausência da chave impede a inicialização. A lista de origens valida as requisições de autenticação; **não habilita CORS**. Nenhum middleware CORS com credenciais foi acrescentado.

O JWT é assinado com HS256, com algoritmo aceito fixado pelo servidor. Contém `sub`, `iat`, `exp`, `jti` e `role`, além de emissor e público. O servidor valida a assinatura e os claims e consulta o banco para obter o usuário ativo e seu perfil atual. O `Max-Age` do cookie acompanha a validade do token. Não há retorno do JWT em JSON, armazenamento em `localStorage` ou autenticação por cabeçalho `Authorization`.

As respostas de usuário contêm somente `id`, `name`, `email`, `role`, `is_active` e `created_at`. O email é validado, normalizado e único. A senha de cadastro aceita de 12 a 128 caracteres, não pode conter somente espaços, é preservada exatamente como enviada e armazenada como hash Argon2id; espaços não são removidos silenciosamente. O cadastro público sempre cria `customer`; enviar `role` ou outros campos não previstos resulta em `422`.

A tabela `users` é criada pela estrutura SQLAlchemy existente sem apagar ou recriar o banco. Não é necessário excluir `cafeteria.db` para adicionar a autenticação. O bootstrap de demonstração fica desabilitado por padrão; sua ativação é explícita, pela variável `DEMO_USERS_ENABLED`.

### Usuários de demonstração

Com o ambiente virtual ativo, execute explicitamente:

```bash
python -m app.create_demo_users --env-file .env
```

O comando solicita nome, email e senha para cada perfil: `admin`, `staff` e `customer`. As senhas são solicitadas sem exibição pelo terminal, com confirmação, e não são recebidas por argumentos da linha de comando. Os três cadastros são feitos em uma transação; emails existentes não são sobrescritos. Sem `--env-file`, configure as variáveis no ambiente antes de executar. Os perfis são usados nas regras da seção Permissões; este comando não cria gerenciamento administrativo de usuários.

A criação automática é feita por `app/bootstrap_demo_users.py`, chamado no `lifespan` de `app/main.py`, após a criação e migração das tabelas e antes do seed de produtos e pedidos. Para utilizá-la, configure `DEMO_USERS_ENABLED=true` e os seis valores de email e senha da tabela acima. No ambiente local, salve esses valores no `.env` e inicie com `--env-file .env`; no Render, configure-os na página **Environment** do serviço da cafeteria.

Os três emails devem ser diferentes. A rotina valida todas as configurações antes de inserir, aplica o mesmo hash Argon2id da autenticação e cria somente contas ausentes. Contas existentes conservam nome, senha e perfil: alterar a senha na variável não troca a senha já salva. Um email existente com perfil incompatível ou conta inativa impede a inicialização, sem promover usuários automaticamente. As credenciais da demonstração publicada são fornecidas pela equipe e não são armazenadas neste README.

### Endpoints e CSRF

| Método | Rota | Comportamento |
| --- | --- | --- |
| `GET` | `/auth/csrf` | Retorna `{"csrf_token": "..."}` e define os cookies necessários ao CSRF. |
| `POST` | `/auth/register` | Recebe `name`, `email` e `password`; cadastra cliente e retorna `201`, sem iniciar login. |
| `POST` | `/auth/login` | Recebe `email` e `password`; retorna usuário seguro, define o cookie JWT e renova o CSRF. |
| `GET` | `/auth/me` | Retorna o usuário autenticado usando `get_current_user`. |
| `POST` | `/auth/logout` | Retorna `204` e remove os cookies de autenticação, CSRF e pré-autenticação. |

Cadastro, login e logout exigem `Origin` presente e permitido, os cookies recebidos e o token no cabeçalho `X-CSRF-Token`. Primeiro obtenha o token em `/auth/csrf`, inclusive antes de cadastrar ou entrar. Após o login, obtenha o token novamente: o anterior deixa de corresponder à autenticação atual.

O CSRF utiliza double-submit assinado com HMAC. Antes do login, sua assinatura está vinculada a um cookie de pré-autenticação HttpOnly assinado; depois do login, fica vinculada ao `jti` do JWT. Copiar um token CSRF de outra autenticação não satisfaz essa vinculação. `/auth/csrf` também permite recuperar o fluxo quando encontra um JWT inválido ou expirado: remove o cookie de autenticação e prepara um novo fluxo anônimo.

Os cookies são exclusivos do host, com `Path=/` e `SameSite=Lax`. Em HTTPS, os nomes são `__Host-cafeteria_auth`, `__Host-cafeteria_csrf` e `__Host-cafeteria_preauth`, com `Secure`; no modo HTTP local, são `cafeteria_auth`, `cafeteria_csrf` e `cafeteria_preauth`. Autenticação e pré-autenticação usam `HttpOnly`. O token CSRF é disponibilizado separadamente no JSON e no cookie CSRF, que não é HttpOnly. `SameSite` complementa a verificação do token e da origem.

Erros: `401` para autenticação ausente, inválida, expirada ou usuário inexistente/inativo; `403` para CSRF/origem inválidos; `409` para email já cadastrado; `422` para entradas inválidas; `429` para excesso de tentativas de login, com `Retry-After`. Login incorreto usa a mesma mensagem genérica para email inexistente, senha incorreta e usuário inativo.

### Exemplo completo com curl

Use Bash, Git Bash no Windows ou terminal equivalente, com Python e curl disponíveis. No PowerShell, o executável é `curl.exe`; a sintaxe de variáveis e pipes do exemplo abaixo é de Bash. Execute com a configuração HTTP local do `.env.example`, mantendo o mesmo host durante todo o fluxo:

```bash
BASE=http://127.0.0.1:8000
ORIGIN=http://127.0.0.1:8000
JAR=cookies-auth.txt

# 1. Preparar cookies e obter CSRF antes da autenticação.
CSRF=$(curl -fsS -c "$JAR" -H "Origin: $ORIGIN" "$BASE/auth/csrf" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')

# 2. Cadastrar. Python solicita a senha sem exibi-la ou gravá-la no histórico.
# Use a mesma senha no login; o email abaixo é apenas um exemplo de cliente.
python -c 'import getpass,json; print(json.dumps({"name":"Cliente de teste","email":"cliente@example.com","password":getpass.getpass("Senha de cadastro (12..128 caracteres): ")}))' \
  | curl -sS -b "$JAR" -c "$JAR" -X POST "$BASE/auth/register" \
    -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF" \
    -H 'Content-Type: application/json' --data-binary @-

# 3. Entrar. O JWT é recebido somente como cookie HttpOnly.
python -c 'import getpass,json; print(json.dumps({"email":"cliente@example.com","password":getpass.getpass("Senha de login: ")}))' \
  | curl -sS -b "$JAR" -c "$JAR" -X POST "$BASE/auth/login" \
    -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF" \
    -H 'Content-Type: application/json' --data-binary @-

# 4. Consultar o usuário autenticado.
curl -sS -b "$JAR" "$BASE/auth/me"

# 5. Obter o CSRF vinculado à autenticação iniciada pelo login.
CSRF=$(curl -fsS -b "$JAR" -c "$JAR" -H "Origin: $ORIGIN" "$BASE/auth/csrf" \
  | python -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')

# 6. Sair e confirmar que /auth/me retorna 401.
curl -sS -i -b "$JAR" -c "$JAR" -X POST "$BASE/auth/logout" \
  -H "Origin: $ORIGIN" -H "X-CSRF-Token: $CSRF"
curl -sS -i -b "$JAR" "$BASE/auth/me"
```

O arquivo de cookies contém credenciais: mantenha-o local e apague-o ao terminar. Repetir o cadastro com o mesmo email produz `409`; nesse caso, continue diretamente pelo login. No Postman, mantenha o cookie jar habilitado, obtenha `csrf_token` pelo GET, copie-o para `X-CSRF-Token` e configure `Origin` nos POSTs. Atualize o token após o login e não configure Bearer Auth.

### Expiração e limites

O token expira em 30 minutos por padrão; não há refresh token, tabela de sessões nem lista de revogação. Logout remove os cookies do navegador, mas **não invalida uma cópia do JWT**: ela continua válida até expirar, enquanto o usuário existir e estiver ativo. Alterar a chave também invalida todos os tokens assinados anteriormente. O perfil é lido novamente do banco a cada autenticação, em vez de confiar no perfil antigo do JWT.

O limitador de login fica na memória, por IP, é protegido para uso por threads e conta tentativas válidas e inválidas. Cada processo mantém seu próprio contador; reinicializações o apagam, e múltiplos workers não compartilham o limite. Ele usa o IP visto pela aplicação e não confia em `X-Forwarded-For`; clientes atrás de um mesmo proxy podem compartilhar a cota. Uma instalação com vários processos precisará de limitação compartilhada, fora do escopo desta etapa.

`HttpOnly` impede que JavaScript leia o cookie de autenticação, mas não elimina XSS: código malicioso executado na origem ainda pode realizar requisições autenticadas e obter CSRF. Senhas e tokens não devem ser registrados em logs.

O enunciado acadêmico proíbe Bearer Token. JWT em cookie continua sendo uma credencial por posse, embora não use o cabeçalho `Authorization: Bearer`. A aceitação dessa técnica depende do professor; esta implementação não afirma aprovação acadêmica.

Referências técnicas: [API do PyJWT](https://pyjwt.readthedocs.io/en/stable/api.html), [API do argon2-cffi](https://argon2-cffi.readthedocs.io/en/stable/api.html) e [proteção CSRF da OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html).

### Uso das dependências de autenticação

Estão disponíveis `app.models.User`, `UserRole`, os schemas seguros de autenticação e as dependências `get_current_user` e `require_csrf`. Exemplo de reutilização em um **novo endpoint**:

```python
from fastapi import Depends

from app.auth.dependencies import get_current_user, require_csrf
from app.models import User


@router.get("/recurso-futuro")
def consultar(user: User = Depends(get_current_user)):
    return {"user_id": user.id, "role": user.role}


@router.post("/recurso-futuro", dependencies=[Depends(require_csrf)])
def alterar(user: User = Depends(get_current_user)):
    # Aplicar aqui as regras do recurso e a autorização definidas pela equipe.
    return {"user_id": user.id}
```

`get_current_user` valida somente o cookie JWT, confirma existência/atividade no banco e entrega o perfil atual. Combine-a com `require_csrf` nas futuras operações autenticadas que alterarem dados. A matriz de permissões e a proteção dos CRUDs estão na seção [Permissões](#permissões). Não existe gerenciamento de usuários pela API.

## Integração com a API de estoque

A cafeteria consulta uma segunda API, a `estoque_api` (pasta `estoque_api/`), que guarda a quantidade de ingredientes de cada produto. Ela tem banco próprio, separado da cafeteria: um SQLite em `estoque.db` (variável `ESTOQUE_DATABASE_URL`, padrão `sqlite:///./estoque.db`). Na subida, o serviço cria a tabela e, se ela estiver vazia, insere o estoque inicial. O id do estoque é o mesmo id do produto.

Para rodar as duas APIs localmente, em dois terminais (as duas leem a mesma `SERVICE_API_KEY` do `.env`):

```bash
python -m uvicorn estoque_api.main:app --port 8001 --env-file .env
python -m uvicorn app.main:app --reload --env-file .env
```

A variável `ESTOQUE_API_URL` aponta para a API de estoque (`http://127.0.0.1:8001` no `.env.example`). Em `development`, se ela estiver vazia a integração fica desligada e a cafeteria funciona como antes. Em produção ela é obrigatória.

Onde a cafeteria usa o estoque:

- `GET /products/{id}/estoque`: busca o produto no banco local e o estoque na API externa, e devolve os dois juntos com o campo `can_sell` (produto ativo no cardápio e com estoque maior que zero).
- `GET /stock` (staff e admin): painel com o saldo de todos os produtos (`product_id`, `name`, `ingredient`, `quantity`, `unit`, `low_stock`).
- `POST /orders`: valida o produto, dá baixa no estoque (`POST /estoque/{id}/baixa`) e só então grava o pedido. Com estoque insuficiente retorna `409` e nada é descontado.
- Se a API de estoque estiver fora do ar, retorna `503`.

Endpoints da API de estoque: `GET /estoque`, `GET /estoque/{product_id}`, `POST /estoque/{product_id}/baixa` e `POST /estoque/{product_id}/estorno`, os dois últimos com `{"quantity": 2}`.

### Consistência entre cafeteria e estoque

Cada serviço tem o seu banco, então não existe uma transação única entre os dois. A consistência vem de duas peças:

- **Baixa atômica.** O estoque desconta com uma única instrução, `UPDATE estoque SET quantity = quantity - :q WHERE product_id = :id AND quantity >= :q`. Se nenhuma linha for afetada, responde `409` (ou `404` se o produto não existe). Não há consulta prévia ao saldo, então dois pedidos simultâneos nunca deixam o saldo negativo.
- **Estorno como compensação.** Tudo que pode recusar o pedido sem efeito colateral (login, CSRF, produto, disponibilidade) é validado antes da baixa. A única falha que sobra depois dela é a gravação do pedido. Nesse caso a cafeteria desfaz a transação local, chama `POST /estoque/{id}/estorno` com a mesma quantidade e responde `500` ("Não foi possível registrar o pedido; o estoque foi devolvido.").

| Situação no `POST /orders` | Resposta | Estoque |
| --- | --- | --- |
| Saldo suficiente e pedido gravado | `201 Created` | Quantidade descontada |
| Saldo insuficiente | `409 Conflict` | Inalterado |
| Pedido não gravado após a baixa | `500` | Devolvido pelo estorno |
| Pedido não gravado e estorno também falha | `500` | Fica baixado; o log registra `ESTORNO FALHOU: produto X, quantidade Y` para ajuste manual |

O último caso só ocorre se o estoque cair entre a baixa e o estorno. Fila e retentativa ficam fora do escopo, como descrito nos riscos do documento de arquitetura.

### Chave de serviço

Todas as rotas de dados do estoque exigem o cabeçalho `X-Service-Key` com o valor de `SERVICE_API_KEY`; a cafeteria o envia em toda chamada. Ficam públicos apenas `/health` (verificação do Render) e `/`, `/docs` e `/openapi.json`, que não expõem dados do estoque. O estoque recusa iniciar sem uma chave válida. A cafeteria também, sempre que a integração estiver ligada (`ESTOQUE_API_URL` preenchida); em produção a URL é obrigatória e deve ser HTTPS, porque a chave viaja em cabeçalho.

| Situação | Resposta |
| --- | --- |
| Chamada direta ao estoque sem a chave, vazia ou errada | `401 Unauthorized` (mesma mensagem nos três casos) |
| Estoque recusa a chave enviada pela cafeteria (valores diferentes nos dois serviços) | `502 Bad Gateway`, "Erro de configuração na integração com o estoque"; o log registra método, caminho e status, nunca a chave |
| Estoque devolve corpo que não é JSON | `502 Bad Gateway` |

```bash
# sem a chave: 401
curl -i http://127.0.0.1:8001/estoque

# com a chave: 200 (lê o valor do .env para a sessão, sem exibi-lo)
SERVICE_API_KEY=$(python -c "from dotenv import dotenv_values; print(dotenv_values('.env')['SERVICE_API_KEY'])")
curl -i -H "X-Service-Key: $SERVICE_API_KEY" http://127.0.0.1:8001/estoque
```

Exemplo, após entrar como staff ou admin e preparar `$JAR` conforme o fluxo de autenticação:

```bash
curl -b "$JAR" http://127.0.0.1:8000/products/1/estoque
curl -b "$JAR" http://127.0.0.1:8000/stock
```

## Delivery com CEP (BrasilAPI)

A Cafeteria consulta a [BrasilAPI](https://brasilapi.com.br) (`GET https://brasilapi.com.br/api/cep/v1/{cep}`, pública e sem autenticação) para transformar o CEP em endereço. O código fica em `app/cep.py`, e a função `buscar_endereco(cep)` é usada tanto pela rota de consulta quanto pelo pedido.

Regras:

- O CEP é validado **antes** de chamar a BrasilAPI: 8 dígitos, com ou sem hífen. Nada além disso chega à URL externa.
- Entrega só em **Fortaleza-CE**.
- Taxa de **R$ 5,00** para Edson Queiroz, Cambeba, Água Fria, Sapiranga e Cidade dos Funcionários (a comparação ignora acento e maiúsculas), e **R$ 9,00** nos demais bairros.
- Cache em memória por 24 h (até 1000 CEPs); respostas de erro não entram no cache.
- Timeout de 5 s. Se a resposta da BrasilAPI não trouxer cidade e UF, é tratada como indisponibilidade.

| Situação | Resposta da Cafeteria |
| --- | --- |
| CEP com formato inválido | `422`, sem chamar a BrasilAPI |
| CEP inexistente (BrasilAPI `404`) | `422` "CEP não encontrado." |
| CEP fora de Fortaleza-CE | `422` "Fora da área de entrega" |
| BrasilAPI fora do ar, lenta ou com resposta inválida | `503` (mesa e viagem seguem funcionando) |
| Estoque sem saldo | `409` "Estoque insuficiente" |
| Estoque fora do ar | `503` |
| Estoque recusou a chave de serviço | `502`, sem expor a chave |

### Consultar o CEP

```bash
curl -b "$JAR" https://cafeteria-api-k9jm.onrender.com/delivery/cep/60160230
# {"cep":"60160230","rua":"Avenida Dom Luís - lado ímpar","bairro":"Meireles","cidade":"Fortaleza","uf":"CE","taxa":9.0}
```

### Pedido com delivery

`POST /orders` aceita um bloco `delivery`. Com ele, `table_number` pode ser omitido, e o pedido é sempre para viagem (`is_takeaway` vira `true`):

```json
{
  "customer_name": "Ana Souza",
  "payment_method": "Pix",
  "quantity": 2,
  "is_takeaway": true,
  "product_id": 1,
  "delivery": { "cep": "60160-230", "number": "500" }
}
```

Resposta `201`: os campos do pedido mais `delivery_fee` e `delivery_address`. O total é `preço × quantidade + taxa` (café a R$ 5,00, 2 unidades e taxa de R$ 9,00 dão R$ 19,00). Sem o bloco `delivery`, o pedido continua como antes (`table_number` obrigatório). O banco existente ganha as colunas de entrega automaticamente na subida (migração em `app/database.py`).

> Observação: a BrasilAPI consulta outros serviços de CEP e, em alguns momentos, devolve `404` para CEPs que existem. Nesse caso o pedido é recusado com `422`; tente de novo ou use outro CEP.

## Página de teste

`GET /teste` serve uma página HTML simples (`app/static/teste.html`) para a demonstração: login e logout, cardápio, consulta de CEP, pedido com ou sem delivery e painel de estoque. A página só chama a própria API, com o login e o CSRF normais; as respostas aparecem com o status HTTP. Localmente, abra `http://127.0.0.1:8000/teste` (a origem precisa estar em `AUTH_ALLOWED_ORIGINS`).

## Deploy no Render

As duas APIs estão publicadas em serviços separados, a partir deste mesmo repositório:

| Serviço | URL | Documentação | Saúde |
| --- | --- | --- | --- |
| Cafeteria API | [API](https://cafeteria-api-k9jm.onrender.com) | [Swagger](https://cafeteria-api-k9jm.onrender.com/docs) | [`/health`](https://cafeteria-api-k9jm.onrender.com/health) |
| Estoque API | [API](https://cafeteria-estoque.onrender.com) | [Swagger](https://cafeteria-estoque.onrender.com/docs) | [`/health`](https://cafeteria-estoque.onrender.com/health) |

### Configuração dos serviços

No painel do Render, crie dois **Web Services**, selecionando este repositório. Em ambos, use **Python 3**, branch `main`, **Root Directory** vazio, plano **Free** e **Health Check Path** `/health`. O arquivo `.python-version` fixa a série Python 3.12.

| Configuração | Cafeteria API | Estoque API |
| --- | --- | --- |
| Build Command | `pip install -r requirements.txt` | `pip install -r estoque_api/requirements.txt` |
| Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` | `uvicorn estoque_api.main:app --host 0.0.0.0 --port $PORT --workers 1` |

Publique primeiro o estoque e confira seu `/health`; depois configure e publique a cafeteria. O `$PORT` é fornecido pelo Render. No estoque, configure também `ESTOQUE_DATABASE_URL=sqlite:///./estoque.db`.

A mesma configuração está descrita no arquivo [`render.yaml`](render.yaml) (Blueprint), que cria os dois serviços. Ele gera a `SERVICE_API_KEY` uma vez e a compartilha entre os dois por um grupo de variáveis. Os valores marcados com `sync: false` (segredo JWT, origens, URL do estoque e contas de demonstração) são pedidos pelo painel na criação. `AUTH_JWT_SECRET` precisa ser preenchida à mão porque o `generateValue` do Render gera base64 comum, e a cafeteria exige base64url. Os serviços já publicados foram criados manualmente; o Blueprint serve para recriar o ambiente do zero.

### Variáveis de produção

Na página **Environment** da cafeteria, configure:

| Variável | Valor |
| --- | --- |
| `AUTH_ENVIRONMENT` | `production` |
| `AUTH_ALLOW_INSECURE_HTTP` | `false` |
| `AUTH_ALLOWED_ORIGINS` | `https://cafeteria-api-k9jm.onrender.com` |
| `AUTH_JWT_SECRET` | Chave aleatória em base64url, gerada com o comando abaixo. |
| `DATABASE_URL` | `sqlite:///./cafeteria.db` |
| `ESTOQUE_API_URL` | `https://cafeteria-estoque.onrender.com` |
| `SERVICE_API_KEY` | A chave de serviço gerada abaixo. Deve ser idêntica à do serviço de estoque. |
| `DEMO_USERS_ENABLED` | `true` |
| `DEMO_ADMIN_EMAIL`, `DEMO_ADMIN_PASSWORD` | Email e senha da conta admin de demonstração. |
| `DEMO_STAFF_EMAIL`, `DEMO_STAFF_PASSWORD` | Email e senha da conta staff de demonstração. |
| `DEMO_CUSTOMER_EMAIL`, `DEMO_CUSTOMER_PASSWORD` | Email e senha da conta customer de demonstração. |

Para gerar a chave, execute localmente com o ambiente virtual ativo e copie somente o resultado para `AUTH_JWT_SECRET` no Render:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

No PowerShell, também pode usar `..venvScriptspython.exe` no lugar de `python`. A origem deve ser a URL base da cafeteria, sem `/` final ou caminho; a URL do estoque também deve ser somente a base, sem `/estoque`. O serviço de estoque só precisa de `SERVICE_API_KEY`, com o mesmo valor da cafeteria; configure-a também na página **Environment** dele. Gere a chave com `python -c "import secrets; print(secrets.token_urlsafe(32))"` e cadastre-a nos dois serviços **antes** de publicar: sem ela nenhum dos dois inicia. Depois de salvar os valores no painel, faça um novo deploy para aplicá-los.

### Como testar a versão publicada

1. Abra os endpoints `/health` das duas APIs e aguarde a resposta `{"status":"ok"}`.
2. No Postman, mantenha os cookies habilitados e faça `GET https://cafeteria-api-k9jm.onrender.com/auth/csrf`, com `Origin: https://cafeteria-api-k9jm.onrender.com`.
3. Copie o `csrf_token` e faça `POST /auth/login` na mesma base, com email e senha da conta de demonstração, os cookies recebidos e os headers `Origin`, `X-CSRF-Token` e `Content-Type: application/json`.
4. Consulte `GET /auth/me` para conferir a conta e o perfil autenticados. Após o login, obtenha um novo CSRF antes de criar ou alterar dados.
5. Repita os testes de autorização e integração da tabela abaixo. Ao trocar de perfil, faça novo login e confirme a conta em `/auth/me`.
6. Para conferir o logout, faça `POST /auth/logout` com cookies, origem e CSRF atualizados; o resultado esperado é `204` e, depois, `401` em `/auth/me`.

Os exemplos de curl da seção Autenticação também podem ser usados online, substituindo as definições de `BASE` e `ORIGIN` por:

```bash
BASE=https://cafeteria-api-k9jm.onrender.com
ORIGIN=https://cafeteria-api-k9jm.onrender.com
```

Em HTTPS, confira nos headers `Set-Cookie` da resposta de login o nome `__Host-cafeteria_auth`, os atributos `Secure`, `HttpOnly`, `Path=/`, `SameSite=lax` e a ausência de `Domain`. O gerenciador de cookies do Postman não suporta `SameSite` nem valida as regras dos prefixos `__Host-`; use o header da resposta para inspecionar os atributos e o navegador para conferir sua aceitação.

### Testes de autorização e integração validados

Os seguintes fluxos foram validados manualmente no ambiente publicado:

| Teste | Resultado |
| --- | --- |
| Admin e staff consultando `GET /products/1/estoque` | `200 OK`, com produto local e estoque externo. |
| Customer consultando `GET /products/1/estoque` | `403 Forbidden`. |
| Customer criando `POST /orders` para um produto disponível | `201 Created`, com redução da quantidade na API de estoque. |
| Customer consultando `GET /orders` | Somente pedidos vinculados à própria conta. |

Para repetir a conferência da baixa, anote `stock.quantity` como staff, crie um pedido como customer e consulte o estoque novamente como staff. Sem outras alterações ou reinícios durante o teste, a diferença deve ser a quantidade pedida. Os três pedidos do seed ficam sem dono e não aparecem para customer.

### Dados e reinicialização

O SQLite do serviço gratuito fica no sistema de arquivos efêmero do Render: reinícios, novos deploys e suspensão por inatividade apagam as alterações locais. Na subida, o `lifespan` cria as tabelas, aplica as migrações e executa o bootstrap dos usuários e o seed de produtos e pedidos. Com as variáveis de demonstração preenchidas, as contas e os dados iniciais são reconstruídos; pedidos criados durante os testes podem desaparecer.

O estoque fica no SQLite próprio (`estoque.db`), que também está no disco efêmero. Em um reinício simples o saldo persiste; num novo deploy ou após a suspensão do plano gratuito, o banco volta às quantidades iniciais do seed, independentemente do banco da cafeteria. Antes da apresentação, abra o `/health` do estoque e espere responder; em seguida, faça o mesmo com a cafeteria. O cliente HTTP atual tem timeout de 5 segundos e pode retornar `503` enquanto o serviço externo ainda estiver iniciando.

Referências: [FastAPI no Render](https://render.com/docs/deploy-fastapi), [variáveis de ambiente](https://render.com/docs/configure-environment-variables), [limitações do plano gratuito](https://render.com/docs/free) e [cookies no Postman](https://learning.postman.com/docs/use/send-requests/response-data/cookies/).

## Limitações conhecidas

- O plano gratuito do Render dorme após 15 min sem uso: acorde os dois serviços (`/health`) antes de usar.
- Disco efêmero: o SQLite volta ao seed a cada deploy (aceitável para demonstração).
- O estorno pode falhar se o Estoque cair entre a baixa e o estorno; o caso fica no log (`ESTORNO FALHOU`) para ajuste manual.
- A chave de serviço compartilhada não expira: a rotação é manual, trocando a variável nos dois serviços.
- Dependência da BrasilAPI: se ela cair, só o delivery fica indisponível.
- O logout remove os cookies, mas não revoga o JWT, que vale até expirar (30 min).

## Equipe e divisão do trabalho

Cada frente foi desenvolvida em branch própria e integrada por pull request (veja o histórico do repositório).

| Integrante | Contribuição |
| --- | --- |
| Rafael Lira | Autenticação (JWT em cookie, CSRF, Argon2, rate limit), campo descrição, Estoque em SQLite com baixa atômica e estorno, compensação no pedido |
| Ygor Prado | Filtros de listagem, bloqueio de pedido de produto indisponível, API de estoque e integração com produtos e pedidos, permissões por perfil |
| Artur Schmidt | Chave de serviço entre Cafeteria e Estoque (`X-Service-Key`), documentação de apresentação |
| Gabriel Alves | Novos campos e regras de negócio da AV1, deploy no Render e contas de demonstração, integração com a BrasilAPI, delivery no pedido, página `/teste`, README e relatório técnico |
