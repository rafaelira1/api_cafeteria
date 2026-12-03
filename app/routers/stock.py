from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import estoque
from app.auth.dependencies import require_roles
from app.database import get_db
from app.models import Product, UserRole
from app.schemas import MessageResponse


router = APIRouter(prefix="/products", tags=["Estoque"])
# painel com o saldo de todos os produtos, para a equipe acompanhar o estoque
painel = APIRouter(prefix="/stock", tags=["Estoque"])

somente_equipe = [Depends(require_roles(UserRole.ADMIN, UserRole.STAFF))]


def exigir_integracao() -> None:
    if estoque.estoque_url() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A API de estoque não está configurada.",
        )


@painel.get(
    "",
    responses={503: {"model": MessageResponse}},
    dependencies=somente_equipe,
    summary="Painel de estoque de todos os produtos",
)
def stock_panel(db: Session = Depends(get_db)):
    exigir_integracao()
    itens = estoque.listar_estoque()
    nomes = {product_id: name for product_id, name in db.execute(select(Product.id, Product.name))}
    return [
        {
            "product_id": item["product_id"],
            # item do Estoque sem produto correspondente no cardápio fica sem nome
            "name": nomes.get(item["product_id"]),
            "ingredient": item["ingredient"],
            "quantity": item["quantity"],
            "unit": item["unit"],
            "low_stock": item["low_stock"],
        }
        for item in itens
    ]


@router.get(
    "/{product_id}/estoque",
    responses={
        404: {"model": MessageResponse},
        503: {"model": MessageResponse},
    },
    dependencies=somente_equipe,
    summary="Mostrar o produto com os dados do estoque externo",
)
def product_with_stock(product_id: int, db: Session = Depends(get_db)):
    exigir_integracao()
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produto com ID {product_id} não encontrado.",
        )
    stock = estoque.consultar_estoque(product_id)
    return {
        "id": product.id,
        "name": product.name,
        "category": product.category,
        "price": product.price,
        "is_available": product.is_available,
        "stock": {
            "ingredient": stock["ingredient"],
            "quantity": stock["quantity"],
            "unit": stock["unit"],
            "low_stock": stock["low_stock"],
        },
        # so aparece como vendavel se esta ativo no cardapio e tem estoque
        "can_sell": product.is_available and stock["quantity"] > 0,
    }
