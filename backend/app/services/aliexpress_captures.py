"""AliExpress captures and deterministic matching of the portal's CSV return."""

import csv
import io
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, field_validator

from app.services.affiliate_batches import validate_link
from app.services.mercado_livre_captures import CapturedProduct as BaseProduct
from app.services.mercado_livre_captures import CaptureFields as BaseFields

MAX_LINKS = 150
URL_IN_CELL = re.compile(r"https://[^\s\"'<>]+", re.I)


def aliexpress_url(value: str) -> str:
    try:
        value = validate_link(value, "aliexpress")
    except HTTPException as exc:
        raise ValueError("Use uma URL HTTPS do AliExpress.") from exc
    url = urlsplit(value)
    if any(ord(char) < 32 for char in value):
        raise ValueError("URL inválida.")
    return urlunsplit(("https", url.hostname, url.path, url.query, ""))


def product_identity(value: str) -> tuple[str, str]:
    url = urlsplit(aliexpress_url(value))
    match = re.fullmatch(r"/(?:item|i)/(\d+)\.html", url.path)
    if not match:
        raise ValueError("Use o link completo de um anúncio do AliExpress (/item/ID.html).")
    return match[1], f"https://www.aliexpress.com/item/{match[1]}.html"


class CapturedProduct(BaseProduct):
    @field_validator("product_url")
    @classmethod
    def product_link(cls, value):
        return product_identity(value)[1]

    @field_validator("image_url")
    @classmethod
    def image_link(cls, value):
        if not value:
            return ""
        url = urlsplit(value)
        host = (url.hostname or "").lower()
        if (url.scheme != "https" or url.username or url.password
                or url.port not in (None, 443)
                or any(char.isspace() or ord(char) < 32 for char in value)
                or not (host == "alicdn.com" or host.endswith(".alicdn.com"))):
            raise ValueError("Use uma imagem HTTPS de alicdn.com.")
        return value


class CaptureFields(BaseFields):
    identity = staticmethod(product_identity)
    items: list[CapturedProduct] = Field(min_length=1, max_length=MAX_LINKS)


class CaptureIn(CaptureFields):
    capture_key: UUID
    source_url: str = Field(min_length=1, max_length=2048)

    @field_validator("source_url")
    @classmethod
    def source_link(cls, value):
        return aliexpress_url(value)


class CaptureUpdate(CaptureFields):
    version: int = Field(ge=1)


def _header_name(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", value).lower()
                   if not unicodedata.combining(char) and char.isalnum())


def _urls_in_cell(value: str) -> list[str]:
    """Extract links when the portal puts them inside text or formulas."""
    return [match.group(0).rstrip(".)]}»") for match in URL_IN_CELL.finditer(value)]


def _tracking_link(value: str) -> str | None:
    try:
        link = validate_link(value, "aliexpress")
    except HTTPException:
        return None
    url = urlsplit(link)
    if url.hostname in {"s.click.aliexpress.com", "a.aliexpress.com"} and url.path:
        return link
    return None


def _source_id_from_cell(value: str, *, allow_id: bool) -> str | None:
    for link in _urls_in_cell(value):
        try:
            return product_identity(link)[0]
        except ValueError:
            pass
    if allow_id:
        # The header identifies this as the product-ID column; membership in
        # ``expected`` below prevents unrelated numeric values from matching.
        match = re.fullmatch(r"\s*(\d+)\s*", value)
        return match.group(1) if match else None
    return None


def parse_returned_links(value: str, originals: list[str], *, confirmed_order: bool = False) -> list[str]:
    """Read batch exports by original URL or by an explicitly labelled product ID."""
    if not originals or len(originals) > MAX_LINKS:
        raise HTTPException(422, "O lote deve conter de 1 a 150 produtos.")
    expected = [product_identity(url)[0] for url in originals]
    text = value.lstrip("\ufeff").strip()
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = list(csv.reader(io.StringIO(text), dialect, strict=True))
    except csv.Error as exc:
        raise HTTPException(422, "CSV inválido. Confira as aspas e as colunas.") from exc
    if len(rows) > MAX_LINKS + 1:
        raise HTTPException(422, "O retorno aceita até 150 produtos e um cabeçalho.")
    header = rows[0] if rows and not any(_urls_in_cell(cell) for cell in rows[0]) else []
    data_rows = rows[1:] if header else rows
    id_columns = {
        index for index, cell in enumerate(header)
        if (any(word in _header_name(cell) for word in ("original", "source", "product", "item", "produto"))
            and any(word in _header_name(cell) for word in ("url", "link", "id")))
        and not any(word in _header_name(cell) for word in ("tracking", "promotion", "affiliate", "afiliado"))
    }
    matched: dict[str, str] = {}
    ordered_tracking: list[str] = []
    for index, row in enumerate(data_rows):
        cells = [cell.strip() for cell in row]
        sources, tracking = [], []
        for column, cell in enumerate(cells):
            source = _source_id_from_cell(cell, allow_id=column in id_columns)
            if source:
                sources.append(source)
            for link in _urls_in_cell(cell):
                tracked = _tracking_link(link)
                if tracked:
                    tracking.append(tracked)
        line = index + 1 + bool(header)
        if not sources and len(tracking) == 1:
            ordered_tracking.append(tracking[0])
            continue
        if len(sources) != 1 or len(tracking) != 1:
            raise HTTPException(422, f"Linha {line}: informe a URL original ou ID do produto e um link de rastreamento.")
        identity = sources[0]
        if identity not in expected or identity in matched:
            raise HTTPException(422, f"Linha {line}: produto repetido ou fora deste lote.")
        matched[identity] = tracking[0]
    if ordered_tracking:
        if matched or not confirmed_order or len(ordered_tracking) != len(expected):
            raise HTTPException(422, "O CSV não identifica todos os produtos. Confirme a ordem apenas para um retorno com links na mesma ordem do lote.")
        if len(set(ordered_tracking)) != len(ordered_tracking):
            raise HTTPException(422, "O retorno contém links de rastreamento repetidos.")
        return ordered_tracking
    if set(matched) != set(expected):
        raise HTTPException(422, "Faltam produtos no retorno. Importe o CSV completo deste lote.")
    if len(set(matched.values())) != len(matched):
        raise HTTPException(422, "O mesmo link de rastreamento foi atribuído a produtos diferentes.")
    return [matched[identity] for identity in expected]
