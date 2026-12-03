import hmac
import os
from functools import lru_cache

from fastapi import Header, HTTPException, status


SERVICE_KEY_HEADER = "X-Service-Key"
SERVICE_KEY_MIN_LENGTH = 32


@lru_cache
def get_service_key() -> bytes:
    """Return SERVICE_API_KEY or refuse to start; the value never enters an error message.

    The same rule lives in app/estoque.py on purpose: the two services are deployed
    independently and the Estoque does not install the Cafeteria package.
    """
    key = os.getenv("SERVICE_API_KEY", "")
    if len(key) < SERVICE_KEY_MIN_LENGTH or not key.isascii() or not key.isprintable() or " " in key:
        raise RuntimeError(
            f"Configure SERVICE_API_KEY com pelo menos {SERVICE_KEY_MIN_LENGTH} caracteres "
            "ASCII, sem espaços (gere com secrets.token_urlsafe(32))."
        )
    return key.encode("ascii")


def exigir_chave_de_servico(
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
) -> None:
    """Allow the request only when it carries the shared service key.

    Missing, empty and wrong keys get the same 401, so a caller learns nothing about
    which part failed. The comparison is constant-time.

    CUIDADO: a missing header must be rejected here, before the comparison. Defaulting
    it to "" would make compare_digest(b"", b"") true whenever SERVICE_API_KEY is empty.
    """
    if not x_service_key or not hmac.compare_digest(
        x_service_key.encode("utf-8"), get_service_key()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chave de serviço ausente ou inválida.",
        )
