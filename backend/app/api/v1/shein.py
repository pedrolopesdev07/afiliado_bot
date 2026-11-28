from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.db.base import User
from app.db.session import get_session
from app.services.product_import import ProductImporter, ProductImportError
from app.services.shein_captures import SheinCapture, SheinProduct, import_capture, shein_url

router = APIRouter(prefix="/shein", tags=["SHEIN"])


@router.post("/captures", status_code=201)
async def create_capture(
    data: SheinCapture,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
):
    return await import_capture(session, user.id, data)


class LinksIn(BaseModel):
    text: str = Field(min_length=1, max_length=103000)


@router.post("/links/preview")
async def preview_links(data: LinksIn, user: User = Depends(current_user)):
    links = list(dict.fromkeys(line.strip() for line in data.text.splitlines() if line.strip()))
    if not 1 <= len(links) <= 50:
        raise HTTPException(422, "Cole de 1 a 50 links da SHEIN, um por linha.")
    try:
        for link in links:
            if len(link) > 2048:
                raise ValueError("Cada link deve ter até 2048 caracteres.")
            shein_url(link)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    items, errors = [], []
    importer = ProductImporter()
    identities = set()
    for link in links:
        try:
            product = await importer.import_url(link)
            if product.marketplace != "shein":
                raise ProductImportError("O link precisa abrir um produto da SHEIN.")
            if product.external_id in identities:
                continue
            item = SheinProduct(
                product_url=product.product_url,
                title=product.title,
                image_url=product.image_url,
                price=product.price,
                original_price=product.original_price,
                discount_percentage=product.discount_percentage or 0,
                category_name=product.category or "",
                affiliate_url=link,
            )
            identities.add(product.external_id)
            items.append(item.model_dump(mode="json"))
        except (ProductImportError, ValidationError) as exc:
            reason = (
                str(exc)
                if isinstance(exc, ProductImportError)
                else "A página retornou dados incompletos. Importe a captura da extensão para este produto."
            )
            errors.append({"url": link, "error": reason})
    return {"source_url": "https://br.shein.com/", "items": items, "errors": errors}
