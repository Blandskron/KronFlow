import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Header, HTTPException, Request, status

from .config import Settings


@dataclass(frozen=True)
class ClientIdentity:
    client_id: str


def bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return token


def authenticate_client(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> ClientIdentity:
    settings: Settings = request.app.state.settings
    token = bearer_token(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_REQUIRED", "message": "Credencial interna requerida."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    # Bytes comparison: compare_digest rejects non-ASCII str with TypeError (a 500).
    presented = token.encode("utf-8", errors="surrogateescape")
    match: str | None = None
    for client_id, client in settings.clients.items():
        # No early exit, so timing does not reveal which client matched.
        if hmac.compare_digest(presented, client.api_key.encode("utf-8")) and client.active:
            match = client_id
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_INVALID", "message": "Credencial interna inválida."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.caller = match
    return ClientIdentity(client_id=match)


def authorize_sender(request: Request, identity: ClientIdentity, sender_key: str) -> None:
    client = request.app.state.settings.clients[identity.client_id]
    if sender_key not in client.allowed_senders:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SENDER_FORBIDDEN", "message": "El cliente no está autorizado para ese remitente."},
        )
