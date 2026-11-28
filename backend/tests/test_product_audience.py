import pytest

from app.services.product_audience import classify_audience, matches_quiz


@pytest.mark.parametrize(("title", "expected"), [
    ("Camisa masculina", "masculino"),
    ("Tênis feminino", "feminino"),
    ("Camiseta para homem e mulher", "unissex"),
    ("Tênis unissex", "unissex"),
    ("Mouse rosa", "nao_identificado"),
    ("Camiseta azul", "nao_identificado"),
])
def test_classification(title, expected):
    assert classify_audience(title) == expected


def test_category_description_and_title_priority():
    assert classify_audience("Camisa", "Moda masculina") == "masculino"
    assert classify_audience("Camisa", description="Modelo feminino") == "feminino"
    assert classify_audience("Perfume masculino", description="Presente para mulher") == "masculino"


def test_quiz_filters_do_not_leak_opposite_or_unknown():
    assert matches_quiz("masculino", "homem")
    assert not matches_quiz("feminino", "homem")
    assert matches_quiz("feminino", "mulher")
    assert not matches_quiz("masculino", "mulher")
    assert matches_quiz("unissex", "mulher")
    assert not matches_quiz("unissex", "mulher", False)
    assert not matches_quiz("nao_identificado", "homem")
