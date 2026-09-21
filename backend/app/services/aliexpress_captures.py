"""AliExpress captures and deterministic matching of the portal's CSV return."""

import csv
import io
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, ValidationError, field_validator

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
    excluded: bool = False
    affiliate_error: str | None = Field(default=None, max_length=4000)
    affiliate_url: str | None = Field(default=None, max_length=8192)

    @field_validator("affiliate_url")
    @classmethod
    def affiliate_link(cls, value):
        if value is not None and not _tracking_link(value):
            raise ValueError("Use um link de rastreamento do AliExpress.")
        return value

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


def parse_original_links(value: str) -> list[str]:
    """Read the single-column CSV exported by the browser capture tool."""
    try:
        rows = list(csv.reader(io.StringIO(value.lstrip("\ufeff")), strict=True))
    except csv.Error as exc:
        raise HTTPException(422, "CSV dos produtos inválido. Confira as aspas e as colunas.") from exc
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if rows and len(rows[0]) == 1 and not rows[0][0].strip().lower().startswith("https://"):
        rows = rows[1:]
    if not rows or len(rows) > MAX_LINKS:
        raise HTTPException(422, "O CSV dos produtos deve conter de 1 a 150 links originais.")
    links = []
    for index, row in enumerate(rows, 1):
        if len(row) != 1:
            raise HTTPException(422, f"Produto {index}: use o CSV de uma coluna exportado pelo capturador.")
        try:
            links.append(product_identity(row[0].strip())[1])
        except ValueError as exc:
            raise HTTPException(422, f"Produto {index}: informe o link original /item/ID.html. O CSV de afiliados deve ser enviado no segundo campo.") from exc
    if len(set(links)) != len(links):
        raise HTTPException(422, "O CSV dos produtos contém links repetidos.")
    return links


def parse_products_csv(value: str) -> list[CapturedProduct]:
    """Import a self-contained extension export; no saved capture lookup."""
    text = value.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = [row for row in csv.reader(io.StringIO(text), dialect, strict=True)
                if any(cell.strip() for cell in row)]
    except csv.Error as exc:
        raise HTTPException(422, "CSV de produtos inválido. Confira as aspas e colunas.") from exc
    header = [cell.strip() for cell in rows[0]] if rows else []
    columns = ["product_url", "title", "image_url", "price", "currency"]
    if len(header) != len(columns) or set(header) != set(columns):
        raise HTTPException(422, "Use o CSV completo de produtos da extensão atualizada. O arquivo só de links é destinado ao portal AliExpress; o retorno de afiliados entra após a revisão.")
    if not 1 <= len(rows) - 1 <= MAX_LINKS:
        raise HTTPException(422, "O CSV deve conter de 1 a 150 produtos.")
    products = []
    identities = set()
    for line, row in enumerate(rows[1:], 2):
        if len(row) != len(header):
            raise HTTPException(422, f"Linha {line}: quantidade de colunas inválida.")
        fields = dict(zip(header, row, strict=True))
        if fields.pop("currency").strip() != "BRL":
            raise HTTPException(422, f"Linha {line}: a moeda deve ser BRL. Não convertemos valores automaticamente.")
        # The exporter prefixes spreadsheet formulas with an apostrophe.
        title = fields["title"]
        if title.startswith("'") and title[1:].lstrip().startswith(("=", "+", "-", "@")):
            fields["title"] = title[1:]
        price = fields["price"].strip()
        if price and not re.fullmatch(r"\d+(?:\.\d{1,2})?", price):
            raise HTTPException(422, f"Linha {line}: preço inválido; use o valor decimal exportado pela extensão.")
        fields["price"] = price or None
        try:
            product = CapturedProduct(**fields)
        except ValidationError as exc:
            raise HTTPException(422, f"Linha {line}: dados de produto inválidos ({exc.errors()[0]['loc'][0]}).") from exc
        if product.product_url in identities:
            raise HTTPException(422, f"Linha {line}: produto repetido no CSV.")
        identities.add(product.product_url)
        products.append(product)
    return products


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


def parse_returned_links(value: str, originals: list[str], *, confirmed_order: bool = False, errors: dict[str, str] | None = None) -> list[str | None]:
    """Match products deterministically; an errors collector enables partial returns.

    Missing/failed identified products occupy a None slot, preserving input order.
    Ambiguous, duplicate and foreign products still reject the entire import.
    """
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
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        raise HTTPException(422, "O CSV de retorno está vazio.")
    if len(rows) > MAX_LINKS + 1:
        raise HTTPException(422, "O retorno aceita até 150 produtos e um cabeçalho.")
    header = rows[0] if rows and not any(_urls_in_cell(cell) for cell in rows[0]) else []
    data_rows = rows[1:] if header else rows
    if data_rows and all(
        len(row) == 1 and _source_id_from_cell(row[0], allow_id=False)
        for row in data_rows
    ):
        raise HTTPException(422, "Este CSV contém apenas links originais dos produtos. Envie esse arquivo ao portal AliExpress e importe aqui o CSV devolvido pelo Ali, com os links de afiliado.")
    id_columns = {
        index for index, cell in enumerate(header)
        if (any(word in _header_name(cell) for word in ("original", "source", "product", "item", "produto"))
            and any(word in _header_name(cell) for word in ("url", "link", "id")))
        and not any(word in _header_name(cell) for word in ("tracking", "promotion", "affiliate", "afiliado"))
    }
    error_columns = {i for i, cell in enumerate(header) if _header_name(cell) in {"errornotes", "error", "erro", "errormessage"}}
    rejected: dict[str, str] = {}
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
        note = "; ".join(cells[c] for c in sorted(error_columns) if c < len(cells) and cells[c])
        if not sources and len(tracking) == 1 and not note:
            ordered_tracking.append(tracking[0])
            continue
        if errors is not None and len(sources) == 1:
            identity = sources[0]
            if identity not in expected or identity in matched or identity in rejected:
                raise HTTPException(422, f"Linha {line}: produto repetido ou fora deste lote.")
            if note or not tracking:
                rejected[identity] = note[:4000] or "O AliExpress não retornou um link afiliado válido para este produto."
                continue
        if len(sources) != 1 or len(tracking) != 1:
            raise HTTPException(422, f"Linha {line}: informe a URL original ou ID do produto e um link de rastreamento.")
        identity = sources[0]
        if identity not in expected or identity in matched:
            raise HTTPException(422, f"Linha {line}: produto repetido ou fora deste lote.")
        matched[identity] = tracking[0]
    if ordered_tracking:
        if matched or rejected or not confirmed_order or len(ordered_tracking) != len(expected):
            raise HTTPException(422, "O CSV não identifica todos os produtos. Confirme a ordem apenas para um retorno com links na mesma ordem do lote.")
        if len(set(ordered_tracking)) != len(ordered_tracking):
            raise HTTPException(422, "O retorno contém links de rastreamento repetidos.")
        return ordered_tracking
    if errors is not None and (matched or rejected):
        for original, identity in zip(originals, expected, strict=True):
            if identity not in matched:
                errors[original] = rejected.get(identity, "Produto ausente no CSV devolvido pelo AliExpress. Gere o link novamente.")
        if len(set(matched.values())) != len(matched):
            raise HTTPException(422, "O mesmo link de rastreamento foi atribuído a produtos diferentes.")
        return [matched.get(identity) for identity in expected]
    if set(matched) != set(expected):
        raise HTTPException(422, "Faltam produtos no retorno. Importe o CSV completo deste lote.")
    if len(set(matched.values())) != len(matched):
        raise HTTPException(422, "O mesmo link de rastreamento foi atribuído a produtos diferentes.")
    return [matched[identity] for identity in expected]
