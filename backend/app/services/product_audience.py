"""Conservative audience classification from explicit product information."""
import re
import unicodedata
from typing import Literal

Audience = Literal["masculino", "feminino", "unissex", "nao_identificado"]
QuizAudience = Literal["homem", "mulher"]

_MALE = re.compile(r"\b(?:masculin[oa]s?|homem|homens|men|man|male|cuecas?)\b")
_FEMALE = re.compile(r"\b(?:feminin[oa]s?|mulher|mulheres|women|woman|female|ladies|vestidos?|saias?|sutias?|calcinhas?)\b")
_UNISEX = re.compile(r"\b(?:unissex|unisex)\b")


def classify_audience(title: str, category: str | None = None,
                      description: str | None = None) -> Audience:
    # Prefer product identity over incidental mentions in marketing descriptions.
    for source in (f"{title} {category or ''}", description or ""):
        text = unicodedata.normalize("NFKD", source.casefold())
        text = "".join(char for char in text if not unicodedata.combining(char))
        male, female = bool(_MALE.search(text)), bool(_FEMALE.search(text))
        if _UNISEX.search(text) or (male and female):
            return "unissex"
        if male:
            return "masculino"
        if female:
            return "feminino"
    return "nao_identificado"


def matches_quiz(audience: Audience, answer: QuizAudience, include_unisex: bool = True) -> bool:
    target = "masculino" if answer == "homem" else "feminino"
    return audience == target or (include_unisex and audience == "unissex")
