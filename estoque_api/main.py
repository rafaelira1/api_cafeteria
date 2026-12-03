from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import APIRouter, Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from estoque_api.database import Base, ItemEstoque, SessionLocal, engine, get_db, seed
from estoque_api.seguranca import exigir_chave_de_servico, get_service_key


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Valida a configuração e prepara o banco antes de aceitar tráfego.

    Sem uma SERVICE_API_KEY válida o serviço nem sobe, em vez de subir e recusar
    (ou, pior, aceitar) cada requisição.
    """
    del app
    get_service_key()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed(db)
    yield


app = FastAPI(
    title="Estoque API",
    description=(
        "API de estoque usada pela Cafeteria API. Os saldos ficam em SQLite (estoque.db), "
        "com baixa atômica e estorno para compensação."
    ),
    version="1.1.0",
    lifespan=lifespan,
)

# Rotas de dados: toda rota declarada neste router exige X-Service-Key.
# Ficam fora dele, em `app`: /health (health check do Render) e /, /docs e
# /openapi.json, que não expõem dados do estoque (Q8 do levantamento).
router = APIRouter(dependencies=[Depends(exigir_chave_de_servico)])


class Movimento(BaseModel):
    """Corpo da baixa e do estorno: quantas unidades sair ou voltar ao estoque."""

    quantity: int = Field(gt=0)


def nao_existe(product_id: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Produto {product_id} não existe no estoque.",
    )


def buscar(product_id: int, db: Session) -> ItemEstoque:
    item = db.get(ItemEstoque, product_id)
    if item is None:
        raise nao_existe(product_id)
    return item


def montar(item: ItemEstoque) -> dict:
    return {
        "product_id": item.product_id,
        "ingredient": item.ingredient,
        "quantity": item.quantity,
        "unit": item.unit,
        "minimum": item.minimum,
        "low_stock": item.quantity <= item.minimum,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
    }


@app.get("/")
def root():
    return {"message": "Estoque API no ar", "documentation": "/docs"}


@app.get("/health")
def health():
    return {"status": "ok"}


@router.get("/estoque")
def listar(db: Session = Depends(get_db)):
    itens = db.scalars(select(ItemEstoque).order_by(ItemEstoque.product_id))
    return [montar(item) for item in itens]


@router.get("/estoque/{product_id}")
def consultar(product_id: int, db: Session = Depends(get_db)):
    return montar(buscar(product_id, db))


@router.post("/estoque/{product_id}/baixa")
def dar_baixa(product_id: int, data: Movimento, db: Session = Depends(get_db)):
    """Desconta o saldo numa única instrução, só se houver saldo suficiente.

    A condição `quantity >= :q` fica dentro do próprio UPDATE: não existe janela
    entre "consultar" e "descontar", então dois pedidos simultâneos nunca deixam
    o saldo negativo. Nenhuma linha afetada significa produto inexistente (404)
    ou saldo insuficiente (409).
    """
    resultado = db.execute(
        update(ItemEstoque)
        .where(
            ItemEstoque.product_id == product_id,
            ItemEstoque.quantity >= data.quantity,
        )
        .values(quantity=ItemEstoque.quantity - data.quantity)
    )
    if resultado.rowcount == 0:
        db.rollback()
        buscar(product_id, db)  # levanta 404 se o produto não existe
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Estoque insuficiente.",
        )
    db.commit()
    return montar(buscar(product_id, db))


@router.post("/estoque/{product_id}/estorno")
def estornar(product_id: int, data: Movimento, db: Session = Depends(get_db)):
    """Devolve ao saldo uma quantidade baixada antes (compensação da Cafeteria)."""
    resultado = db.execute(
        update(ItemEstoque)
        .where(ItemEstoque.product_id == product_id)
        .values(quantity=ItemEstoque.quantity + data.quantity)
    )
    if resultado.rowcount == 0:
        db.rollback()
        raise nao_existe(product_id)
    db.commit()
    return montar(buscar(product_id, db))


app.include_router(router)
