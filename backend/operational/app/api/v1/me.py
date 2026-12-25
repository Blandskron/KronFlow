"""The profile of the person of the session, and the pictures of KronFlow."""

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.internal.identity import decide
from app.api.v1.company import of_the_product, picture
from app.core.database import get_db
from app.core.security import CurrentPrincipal, get_current_principal
from app.schemas.company import ProfileUpdate
from app.services import account, product_media

router = APIRouter(prefix="/api/v1/me", tags=["Profile"])
media_router = APIRouter(tags=["Media"])
person = of_the_product(get_current_principal)


@router.get("")
def profile(principal: CurrentPrincipal = Depends(person)):
    return decide(account.profile, int(principal.user_id))


@router.patch("")
def update_profile(body: ProfileUpdate, principal: CurrentPrincipal = Depends(person)):
    return decide(account.update_profile, int(principal.user_id), body.model_dump(exclude_none=True))


@router.put("/avatar")
def set_avatar(image: UploadFile, principal: CurrentPrincipal = Depends(person)):
    return decide(account.set_avatar, int(principal.user_id), picture(image, "avatar"))


@router.delete("/avatar")
def remove_avatar(principal: CurrentPrincipal = Depends(person)):
    return decide(account.set_avatar, int(principal.user_id))


@media_router.get("/media/{name}", response_class=Response)
def media(name: str, db: Session = Depends(get_db)):
    content = product_media.read(db, name)
    if content is None:
        raise HTTPException(404, "Not found")
    # A new picture has a new address, so this one never changes.
    return Response(content, media_type="image/webp", headers={
        "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox", "Cross-Origin-Resource-Policy": "same-origin",
    })
