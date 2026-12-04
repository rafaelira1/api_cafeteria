import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import cep as cep_service
from app import estoque
from app.auth.dependencies import get_current_user, require_csrf, require_roles
from app.database import get_db
from app.models import Order, Product, User, UserRole
from app.schemas import (
    MessageResponse,
    OrderCreate,
    OrderReplace,
    OrderResponse,
    OrderStatus,
    OrderUpdate,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orders", tags=["Orders"])

# customer so cria e ve os proprios pedidos, staff atende, admin pode tudo
equipe = [Depends(require_roles(UserRole.ADMIN, UserRole.STAFF)), Depends(require_csrf)]
somente_admin = [Depends(require_roles(UserRole.ADMIN)), Depends(require_csrf)]


def find_order(order_id: int, db: Session) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pedido com ID {order_id} não encontrado.",
        )
    return order


def check_owner(order: Order, user: User) -> None:
    if user.role == UserRole.CUSTOMER and order.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Você só pode ver os seus próprios pedidos.",
        )


def find_product(product_id: int, db: Session) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Produto com ID {product_id} não encontrado.",
        )
    return product


def calculate_total(product: Product, quantity: int, delivery_fee: float | None = None) -> float:
    return round(product.price * quantity + (delivery_fee or 0), 2)


def montar_endereco(endereco: cep_service.EnderecoEntrega, numero: str) -> str:
    """Texto único do endereço; partes vazias (CEP sem rua, por exemplo) ficam de fora."""
    partes = [endereco.rua, numero, endereco.bairro, f"{endereco.cidade}-{endereco.uf}"]
    return ", ".join(parte for parte in partes if parte)


def ensure_available(product: Product) -> None:
    if not product.is_available:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"O produto '{product.name}' não está disponível no momento.",
        )


def salvar_pedido(db: Session, order: Order) -> Order:
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def salvar_pedido_com_compensacao(
    db: Session, order: Order, product_id: int, quantity: int
) -> Order:
    """Salva um pedido cuja baixa no Estoque já foi feita; se falhar, estorna a baixa.

    Cafeteria e Estoque têm bancos separados, então não há transação única entre os
    dois. A compensação mantém os sistemas coerentes: o pedido que não foi gravado
    devolve ao Estoque a quantidade baixada. Se o próprio estorno falhar (Estoque
    fora do ar entre as duas chamadas), o caso fica registrado em log para ajuste
    manual, como previsto nos riscos do documento de arquitetura.
    """
    try:
        return salvar_pedido(db, order)
    except Exception as erro:
        db.rollback()
        logger.exception(
            "Falha ao salvar o pedido do produto %s após a baixa; estornando %s unidade(s).",
            product_id, quantity,
        )
        try:
            estoque.estornar(product_id, quantity)
        except HTTPException:
            logger.error(
                "ESTORNO FALHOU: produto %s, quantidade %s. "
                "O Estoque ficou com a baixa de um pedido que não existe; ajuste manual necessário.",
                product_id, quantity,
            )
            detail = "Não foi possível registrar o pedido."
        else:
            detail = "Não foi possível registrar o pedido; o estoque foi devolvido."
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=detail,
        ) from erro


@router.get("", response_model=list[OrderResponse], summary="Listar pedidos")
def list_orders(
    order_status: OrderStatus | None = Query(default=None, alias="status"),
    is_takeaway: bool | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(Order)
    if user.role == UserRole.CUSTOMER:
        query = query.where(Order.user_id == user.id)
    if order_status is not None:
        query = query.where(Order.status == order_status)
    if is_takeaway is not None:
        query = query.where(Order.is_takeaway == is_takeaway)
    return db.scalars(query.order_by(Order.id)).all()


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    responses={404: {"model": MessageResponse}},
    summary="Mostrar um pedido",
)
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    order = find_order(order_id, db)
    check_owner(order, user)
    return order


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    responses={404: {"model": MessageResponse}},
    dependencies=[Depends(get_current_user), Depends(require_csrf)],
    summary="Criar pedido",
)
def create_order(
    data: OrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Tudo que pode recusar o pedido sem efeito colateral vem antes da baixa no
    # Estoque: assim a única falha que exige compensação é a gravação do pedido.
    product = find_product(data.product_id, db)
    ensure_available(product)
    campos = data.model_dump(exclude={"delivery", "table_number", "is_takeaway"})
    entrega = {}
    taxa = None
    if data.delivery is None:
        campos.update(table_number=data.table_number, is_takeaway=data.is_takeaway)
    else:
        # O CEP é consultado antes da baixa: CEP inválido, fora da área ou BrasilAPI
        # fora do ar recusam o pedido sem tocar no Estoque. Delivery é sempre para viagem.
        endereco = cep_service.buscar_endereco(data.delivery.cep)
        taxa = endereco.taxa
        campos.update(table_number=0, is_takeaway=True)
        entrega = {
            "delivery_cep": endereco.cep,
            "delivery_number": data.delivery.number,
            "delivery_address": montar_endereco(endereco, data.delivery.number),
            "delivery_fee": taxa,
        }
    order = Order(
        **campos,
        **entrega,
        total_amount=calculate_total(product, data.quantity, taxa),
        user_id=user.id,
    )
    if not estoque.estoque_url():
        return salvar_pedido(db, order)
    # Baixa atômica: sem saldo, o Estoque responde 409 e nada foi descontado.
    estoque.dar_baixa(product.id, data.quantity)
    return salvar_pedido_com_compensacao(db, order, product.id, data.quantity)


@router.put(
    "/{order_id}",
    response_model=OrderResponse,
    responses={404: {"model": MessageResponse}},
    dependencies=somente_admin,
    summary="Substituir pedido",
)
def replace_order(order_id: int, data: OrderReplace, db: Session = Depends(get_db)):
    order = find_order(order_id, db)
    product = find_product(data.product_id, db)
    ensure_available(product)
    for field, value in data.model_dump().items():
        setattr(order, field, value)
    order.total_amount = calculate_total(product, data.quantity, order.delivery_fee)
    db.commit()
    db.refresh(order)
    return order


@router.patch(
    "/{order_id}",
    response_model=OrderResponse,
    responses={404: {"model": MessageResponse}},
    dependencies=equipe,
    summary="Editar parcialmente um pedido",
)
def update_order(order_id: int, data: OrderUpdate, db: Session = Depends(get_db)):
    order = find_order(order_id, db)
    changes = data.model_dump(exclude_unset=True)
    if "product_id" in changes or "quantity" in changes:
        product_id = changes.get("product_id", order.product_id)
        quantity = changes.get("quantity", order.quantity)
        product = find_product(product_id, db)
        if "product_id" in changes:
            ensure_available(product)
        changes["total_amount"] = calculate_total(product, quantity, order.delivery_fee)
    for field, value in changes.items():
        setattr(order, field, value)
    db.commit()
    db.refresh(order)
    return order


@router.delete(
    "/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": MessageResponse}},
    dependencies=somente_admin,
    summary="Apagar pedido",
)
def delete_order(order_id: int, db: Session = Depends(get_db)):
    order = find_order(order_id, db)
    db.delete(order)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
