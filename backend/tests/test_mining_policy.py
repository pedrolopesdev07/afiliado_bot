from types import SimpleNamespace

import pytest

from app.services.mining_policy import mining_exclusion


@pytest.mark.parametrize("title,category", [
    ("Café torrado 500g", ""), ("Chocolate ao leite", ""),
    ("Arroz branco 5kg", ""),
    ("Produto sem nome claro", "Alimentos e Bebidas"),
])
def test_always_excludes_food(title, category):
    assert mining_exclusion(SimpleNamespace(marketplace="shopee", title=title, category_name=category, sales_count=10000))


@pytest.mark.parametrize("title", ["Cafeteira elétrica", "Forma para chocolate", "Pote para arroz", "Fone Bluetooth"])
def test_does_not_confuse_kitchenware_with_food(title):
    assert mining_exclusion(SimpleNamespace(marketplace="shopee", title=title, category_name=None, sales_count=300)) is None


@pytest.mark.parametrize("sales,excluded", [(None, True), (0, True), (99, True), (100, False), (299, False), (1000, False)])
def test_mandatory_product_sales_floor(sales, excluded):
    result = mining_exclusion(SimpleNamespace(marketplace="shopee", title="Fone Bluetooth", category_name=None, sales_count=sales))
    assert bool(result) is excluded


def test_food_category_blocks_even_without_food_words_in_title():
    assert mining_exclusion(SimpleNamespace(marketplace="shopee", title="Kit especial da marca",
        category_name=None, category_ids=["100629", "100645"], sales_count=5000))


@pytest.mark.parametrize("title", ["Whey protein chocolate 900g", "Creatina 300g", "Pré-treino frutas", "BCAA em pó"])
def test_gym_supplements_are_allowed_even_in_food_category(title):
    assert mining_exclusion(SimpleNamespace(marketplace="shopee", title=title,
        category_name="Alimentos e Bebidas", category_ids=["100629"], sales_count=100)) is None
