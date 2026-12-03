from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import APIRouter, Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from estoque_api.seguranca import exigir_chave_de_servico, get_service_key


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Valida a configuração antes de aceitar tráfego.

    Sem uma SERVICE_API_KEY válida o serviço nem sobe, em vez de subir e recusar
    (ou, pior, aceitar) cada requisição.
    """
    del app
    get_service_key()
    yield


app = FastAPI(
    title="Estoque API",
    description="API de estoque usada pela Cafeteria API. Os dados ficam em memória.",
    version="1.0.0",
    lifespan=lifespan,
)

# Rotas de dados: toda rota declarada neste router exige X-Service-Key.
# Ficam fora dele, em `app`: /health (health check do Render) e /, /docs e
# /openapi.json, que não expõem dados do estoque (Q8 do levantamento).
router = APIRouter(dependencies=[Depends(exigir_chave_de_servico)])

# o id bate com o id do produto na cafeteria
estoque = {
    1: {"ingredient": "Grãos de café", "quantity": 40, "unit": "doses", "minimum": 10},
    2: {"ingredient": "Massa de pão de queijo", "quantity": 25, "unit": "unidades", "minimum": 8},
    3: {"ingredient": "Massa de bolo de chocolate", "quantity": 0, "unit": "fatias", "minimum": 4},
}


class Baixa(BaseModel):
    quantity: int = Field(gt=0)


def montar(product_id: int):
    item = estoque.get(product_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produto {product_id} não existe no estoque.",
        )
    return {
        "product_id": product_id,
        **item,
        "low_stock": item["quantity"] <= item["minimum"],
        "checked_at": datetime.now().isoformat(timespec="seconds"),
    }


@app.get("/")
def root():
    return {"message": "Estoque API no ar", "documentation": "/docs"}


@app.get("/health")
def health():
    return {"status": "ok"}


@router.get("/estoque")
def listar():
    return [montar(product_id) for product_id in estoque]


@router.get("/estoque/{product_id}")
def consultar(product_id: int):
    return montar(product_id)


@router.post("/estoque/{product_id}/baixa")
def dar_baixa(product_id: int, data: Baixa):
    item = estoque.get(product_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produto {product_id} não existe no estoque.",
        )
    if item["quantity"] < data.quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Estoque insuficiente.",
        )
    item["quantity"] -= data.quantity
    return montar(product_id)


app.include_router(router)
