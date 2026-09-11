import pytest
from pydantic import ValidationError

from app.api.v1.automation import router as automation_router
from app.api.v1.mercado_livre import router as captures_router
from app.schemas import MiningRuleIn, MiningRunIn
from app.services.marketplaces import MarketplaceError, ShopeeProvider, provider_for


def test_only_shopee_can_be_mined_automatically():
    assert isinstance(provider_for("shopee"), ShopeeProvider)
    with pytest.raises(MarketplaceError):
        provider_for("mercado_livre")
    with pytest.raises(ValidationError):
        MiningRuleIn(name="Old rule", marketplace="mercado_livre")
    with pytest.raises(ValidationError):
        MiningRunIn(marketplace="mercado_livre")


def test_capture_routes_survive_without_external_api_routes():
    paths = {route.path for route in captures_router.routes + automation_router.routes}
    assert {
        "/mercado-livre/captures",
        "/mercado-livre/captures/{capture_id}/prepare",
        "/mercado-livre/selections",
    } <= paths
    assert not any(path.startswith("/marketplaces/mercado-livre") for path in paths)
    assert not paths.intersection({
        "/mercado-livre/search", "/mercado-livre/categories",
        "/mercado-livre/trends", "/mercado-livre/category-suggestion",
    })
