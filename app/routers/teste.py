from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse


router = APIRouter(tags=["Teste"])

# Lida uma vez na subida: a página é um arquivo único, sem dependências externas.
PAGINA = (Path(__file__).resolve().parent.parent / "static" / "teste.html").read_text(
    encoding="utf-8"
)


@router.get(
    "/teste",
    response_class=HTMLResponse,
    summary="Página de teste para a demonstração",
)
def pagina_de_teste():
    """Página HTML pública. Ela só chama a própria API, com o login e o CSRF normais."""
    return PAGINA
