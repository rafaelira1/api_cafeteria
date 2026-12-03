"""Banco próprio da Estoque API (estoque.db), separado do banco da Cafeteria.

A variável tem nome próprio (ESTOQUE_DATABASE_URL) para não colidir com o
DATABASE_URL da Cafeteria quando os dois serviços rodam com o mesmo .env local.
"""
import os

from sqlalchemy import Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


DATABASE_URL = os.getenv("ESTOQUE_DATABASE_URL", "sqlite:///./estoque.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


class ItemEstoque(Base):
    """Saldo de um ingrediente; product_id é o mesmo id do produto na Cafeteria."""

    __tablename__ = "estoque"

    product_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingredient: Mapped[str] = mapped_column(String(100), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False)
    minimum: Mapped[int] = mapped_column(Integer, nullable=False)


ITENS_INICIAIS = [
    ItemEstoque(product_id=1, ingredient="Grãos de café", quantity=40, unit="doses", minimum=10),
    ItemEstoque(product_id=2, ingredient="Massa de pão de queijo", quantity=25, unit="unidades", minimum=8),
    ItemEstoque(product_id=3, ingredient="Massa de bolo de chocolate", quantity=0, unit="fatias", minimum=4),
]


def seed(db: Session) -> None:
    """Insere o estoque inicial só quando a tabela está vazia.

    No Render o disco é efêmero: cada deploy começa com o banco vazio e volta a
    este estado. Em um banco que já tem dados, nada é alterado.
    """
    if db.scalar(select(ItemEstoque).limit(1)) is not None:
        return
    db.add_all(
        ItemEstoque(
            product_id=item.product_id,
            ingredient=item.ingredient,
            quantity=item.quantity,
            unit=item.unit,
            minimum=item.minimum,
        )
        for item in ITENS_INICIAIS
    )
    db.commit()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
