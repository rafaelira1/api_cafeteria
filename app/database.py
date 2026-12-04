import os
import sqlite3

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./cafeteria.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


if DATABASE_URL.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
        del connection_record
        if isinstance(dbapi_connection, sqlite3.Connection):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_product_description() -> None:
    """Add the optional description to existing databases without losing data."""
    with engine.begin() as connection:
        columns = inspect(connection).get_columns("products")
        if not any(column["name"] == "description" for column in columns):
            connection.execute(
                text("ALTER TABLE products ADD COLUMN description VARCHAR(1000)")
            )


def migrate_order_user_id() -> None:
    """Adiciona o dono do pedido em bancos que ja existem, sem perder dados."""
    with engine.begin() as connection:
        columns = inspect(connection).get_columns("orders")
        if not any(column["name"] == "user_id" for column in columns):
            connection.execute(
                text(
                    "ALTER TABLE orders ADD COLUMN user_id INTEGER "
                    "REFERENCES users(id) ON DELETE SET NULL"
                )
            )


def migrate_order_delivery() -> None:
    """Adiciona as colunas de entrega em bancos que ja existem, sem perder dados."""
    colunas = {
        "delivery_cep": "VARCHAR(8)",
        "delivery_number": "VARCHAR(10)",
        "delivery_address": "VARCHAR(300)",
        "delivery_fee": "FLOAT",
    }
    with engine.begin() as connection:
        existentes = {c["name"] for c in inspect(connection).get_columns("orders")}
        for nome, tipo in colunas.items():
            if nome not in existentes:
                connection.execute(text(f"ALTER TABLE orders ADD COLUMN {nome} {tipo}"))
