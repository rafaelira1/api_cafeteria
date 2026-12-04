from dataclasses import asdict

from fastapi import APIRouter, Depends

from app import cep as cep_service
from app.auth.dependencies import get_current_user
from app.schemas import EnderecoEntregaResponse, MessageResponse


router = APIRouter(prefix="/delivery", tags=["Delivery"])


@router.get(
    "/cep/{cep}",
    response_model=EnderecoEntregaResponse,
    responses={422: {"model": MessageResponse}, 503: {"model": MessageResponse}},
    dependencies=[Depends(get_current_user)],
    summary="Consultar CEP: endereço e taxa de entrega",
)
def consultar_cep(cep: str):
    return asdict(cep_service.buscar_endereco(cep))
