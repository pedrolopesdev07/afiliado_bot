from abc import ABC, abstractmethod


class AffiliateProvider(ABC):
    @abstractmethod
    async def convert_url(self, url: str) -> str: ...
    @abstractmethod
    def validate_url(self, url: str) -> bool: ...


class ManualAffiliateProvider(AffiliateProvider):
    async def convert_url(self, url: str) -> str:
        return url

    def validate_url(self, url: str) -> bool:
        return url.startswith(("http://", "https://"))
