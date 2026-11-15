"""Mandatory exclusions for newly mined offers, independent of user filters."""
import re
import unicodedata


def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


FOOD = re.compile(
    r"\b(alimentos?|bebidas?|food|beverages|groceries|comestiveis|comestivel|arroz|feijao|macarrao|farinha|"
    r"acucar|sal|azeite|oleo de (?:soja|milho|girassol)|cafe|cafes|cha|chas|"
    r"chocolate|chocolates|bombom|bombons|balas?|doces?|biscoitos?|bolachas?|salgadinhos?|"
    r"leite|queijo|queijos|iogurte|manteiga|margarina|carne|carnes|frango|"
    r"sardinha|atum|pao|paes|bolo|bolos|mel|geleia|granola|aveia|castanhas?|"
    r"amendoim|pipoca|tempero|temperos|molho|molhos|ketchup|maionese|"
    r"suco|sucos|refrigerante|cerveja|vinho|whisky|vodka|energetico|frutas?|"
    r"legumes|verduras|banana|maca|laranja|abacaxi|coco|tomate|batata|"
    r"agua mineral|whey|creatina|suplemento alimentar|racao|petiscos?)\b"
)
NON_FOOD = re.compile(
    r"\b(cafeteira|moedor|maquina|forma|formas|molde|moldes|panela|panelas|"
    r"pote|potes|porta|recipiente|recipientes|dispenser|xicara|xicaras|copo|copos|"
    r"garrafa|garrafas|filtro|filtros|coador|colher|prato|kit utensilios|"
    r"perfume|shampoo|sabonete|hidratante|mascara|brinquedo|fantasia|"
    r"embalagem|embalagens|adesivo|camiseta|almofada|livro|balanca|comedouro)\b"
)
GYM_SUPPLEMENT = re.compile(
    r"\b(whey|creatina|bcaa|hipercalorico|pre[- ]?treino|pos[- ]?treino|"
    r"beta[- ]?alanina|glutamina|caseina|albumina|proteina em po)\b"
)


def mining_exclusion(product):
    category = normalized(product.category_name or "")
    title = normalized(product.title)
    category_ids = {str(value) for value in getattr(product, "category_ids", [])}
    category_ids.add(str(getattr(product, "category_id", "")))
    food_category = product.marketplace == "shopee" and "100629" in category_ids
    supplement = bool(GYM_SUPPLEMENT.search(title))
    if not supplement and (food_category or FOOD.search(category) or (FOOD.search(title) and not NON_FOOD.search(title))):
        return "Alimento ou bebida bloqueado"
    if product.sales_count is None or product.sales_count < 100:
        return "Produto com menos de 100 vendas ou vendas não informadas"
    return None
