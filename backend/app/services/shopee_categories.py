"""Affiliate category IDs (different from the storefront's 11-million IDs)."""

SHOPEE_CATEGORY_IDS = {
    "acessorios-de-moda": "100009",
    "acessorios-para-veiculos": "102187",
    "alimentos-e-bebidas": "100629",
    "animais-domesticos": "100631",
    "automoveis": "100640",
    "beleza": "100630",
    "bolsas-femininas": "100016",
    "bolsas-masculinas": "100533",
    "brinquedos-e-hobbies": "100639",
    "casa-e-construcao": "100636",
    "celulares-e-dispositivos": "100013",
    "computadores-e-acessorios": "100644",
    "cameras-e-drones": "100635",
    "eletrodomesticos": "100010",
    "esportes-e-lazer": "100637",
    "jogos-e-consoles": "100634",
    "livros-e-revistas": "100643",
    "moda-infantil": "100633",
    "motocicletas": "100641",
    "mae-e-bebe": "100632",
    "papelaria": "100638",
    "relogios": "100534",
    "roupas-femininas": "100017",
    "roupas-masculinas": "100011",
    "sapatos-femininos": "100532",
    "sapatos-masculinos": "100012",
    "saude": "100001",
    "viagens-e-bagagens": "100018",
    "audio": "100535",
}


def category_id(category):
    return category.external_id or SHOPEE_CATEGORY_IDS.get(category.slug)
