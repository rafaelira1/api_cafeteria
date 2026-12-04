from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OrderStatus = Literal["pending", "preparing", "ready", "delivered", "cancelled"]


class ProductBase(BaseModel):
    name: ShortText = Field(max_length=100, examples=["Pão de Queijo"])
    description: str | None = Field(default=None, max_length=1000)
    category: ShortText = Field(max_length=50, examples=["Salgados"])
    price: float = Field(gt=0, examples=[6.5])
    size: ShortText = Field(max_length=30, examples=["Unidade"])
    is_available: bool = Field(examples=[True])
    calories: int = Field(ge=0, examples=[180])


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    name: ShortText | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=1000)
    category: ShortText | None = Field(default=None, max_length=50)
    price: float | None = Field(default=None, gt=0)
    size: ShortText | None = Field(default=None, max_length=30)
    is_available: bool | None = None
    calories: int | None = Field(default=None, ge=0)


class ProductResponse(ProductBase):
    model_config = ConfigDict(from_attributes=True)

    id: int


class OrderBase(BaseModel):
    customer_name: ShortText = Field(max_length=100, examples=["Ana Souza"])
    table_number: int = Field(gt=0, examples=[4])
    payment_method: ShortText = Field(max_length=30, examples=["Pix"])
    quantity: int = Field(gt=0, examples=[2])
    status: OrderStatus = Field(default="pending", examples=["pending"])
    is_takeaway: bool = Field(examples=[False])
    product_id: int = Field(gt=0, examples=[1])


class OrderReplace(OrderBase):
    """Corpo do PUT: substitui o pedido inteiro, sempre com mesa."""


class DeliveryRequest(BaseModel):
    cep: ShortText = Field(max_length=9, examples=["60811-905"])
    number: ShortText = Field(max_length=10, examples=["1321"])


class OrderCreate(OrderBase):
    """Corpo do POST: pedido de mesa (table_number) ou de delivery (delivery)."""

    table_number: int | None = Field(default=None, gt=0, examples=[4])
    delivery: DeliveryRequest | None = None

    @model_validator(mode="after")
    def exigir_mesa_ou_delivery(self):
        if self.delivery is None and self.table_number is None:
            raise ValueError("Informe a mesa (table_number) ou os dados de delivery.")
        return self


class OrderUpdate(BaseModel):
    customer_name: ShortText | None = Field(default=None, max_length=100)
    table_number: int | None = Field(default=None, gt=0)
    payment_method: ShortText | None = Field(default=None, max_length=30)
    quantity: int | None = Field(default=None, gt=0)
    status: OrderStatus | None = None
    is_takeaway: bool | None = None
    product_id: int | None = Field(default=None, gt=0)


class OrderResponse(OrderBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    # pedidos de delivery não têm mesa: o banco guarda 0 e a API devolve null
    table_number: int | None = None
    total_amount: float = Field(ge=0)
    delivery_fee: float | None = None
    delivery_address: str | None = None

    @field_validator("table_number")
    @classmethod
    def sem_mesa_no_delivery(cls, value):
        return value or None


class MessageResponse(BaseModel):
    detail: str


class EnderecoEntregaResponse(BaseModel):
    cep: str = Field(examples=["60811905"])
    rua: str = Field(examples=["Avenida Washington Soares 1321"])
    bairro: str = Field(examples=["Edson Queiroz"])
    cidade: str = Field(examples=["Fortaleza"])
    uf: str = Field(examples=["CE"])
    taxa: float = Field(examples=[5.0])
