from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.auth.config import get_auth_settings
from app.bootstrap_demo_users import populate_demo_users
from app.database import (
    Base,
    SessionLocal,
    engine,
    migrate_order_delivery,
    migrate_order_user_id,
    migrate_product_description,
)
from app.estoque import get_estoque_settings
from app.routers import auth, delivery, orders, products, stock, teste
from app.seed import populate_database


@asynccontextmanager
async def lifespan(app: FastAPI):
    del app
    get_auth_settings()  # Refuse startup without a strong key and explicit origins.
    get_estoque_settings()  # Refuse startup in production without a valid Estoque setup.
    Base.metadata.create_all(bind=engine)
    migrate_product_description()
    migrate_order_user_id()
    migrate_order_delivery()
    with SessionLocal() as db:
        populate_demo_users(db)
        populate_database(db)
    yield


app = FastAPI(
    title="Cafeteria API",
    description=(
        "API REST para gerenciar os itens do cardápio e os pedidos dos clientes "
        "de uma cafeteria. Os dados são persistidos localmente em SQLite."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(products.router)
app.include_router(stock.router)
app.include_router(stock.painel)
app.include_router(orders.router)
app.include_router(auth.router)
app.include_router(delivery.router)
app.include_router(teste.router)

@app.get("/", tags=["Status"], summary="Apresentar a API")
def root():
    return {
        "message": "Bem-vindo à Cafeteria API!",
        "documentation": "/docs",
    }


@app.get("/health", tags=["Status"], summary="Verificar a saúde da API")
def health():
    return {"status": "ok"}
