import unittest
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.api.v1.router import dashboard
from app.db.base import (
    Base,
    CommissionRate,
    DestinationType,
    Offer,
    Product,
    Publication,
    PublicationStatus,
    TelegramBot,
    TelegramDestination,
    User,
    WhatsAppAccount,
    WhatsAppDestination,
    WhatsAppPublication,
)


@compiles(JSONB, "sqlite")
def sqlite_jsonb(_type, compiler, **kwargs):
    return "JSON"


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_potential_commission_counts_each_offer_once_across_channels(self):
        async with self.sessions() as session:
            user = User(email="dashboard@test.local", password_hash="test")
            session.add(user)
            await session.flush()

            bot = TelegramBot(
                user_id=user.id,
                name="Bot",
                telegram_id="123",
                token_encrypted="test",
            )
            session.add(bot)
            await session.flush()

            destination = TelegramDestination(
                user_id=user.id,
                bot_id=bot.id,
                name="Canal",
                chat_id="123",
                destination_type=DestinationType.channel,
                bot_can_post=True,
            )
            session.add(destination)
            await session.flush()
            whatsapp_account = WhatsAppAccount(user_id=user.id, nickname="WhatsApp")
            session.add(whatsapp_account)
            await session.flush()
            whatsapp_destination = WhatsAppDestination(
                user_id=user.id,
                account_id=whatsapp_account.id,
                group_id="group-123",
                name="Grupo",
            )
            session.add(whatsapp_destination)
            session.add(
                CommissionRate(
                    marketplace="mercado_livre",
                    affiliate_profile="generalist",
                    category_name="Informática",
                    direct_rate=Decimal("5"),
                    indirect_rate=Decimal("2.5"),
                    coupon_rate=Decimal("3"),
                    effective_from=datetime(2026, 1, 1, tzinfo=UTC),
                )
            )
            await session.flush()

            offers = []
            for index in range(2):
                product = Product(
                    marketplace="mercado_livre",
                    external_id=f"MLB{index}",
                    title=f"Produto {index}",
                    image_url="https://example.com/image.jpg",
                    product_url=f"https://example.com/{index}",
                    price=Decimal("100"),
                )
                session.add(product)
                await session.flush()
                offer = Offer(
                    user_id=user.id,
                    product_id=product.id,
                    price_snapshot=Decimal("100"),
                    generated_text="Oferta",
                    estimated_direct_commission=Decimal("10.00"),
                )
                session.add(offer)
                await session.flush()
                offers.append(offer)

            legacy_product = Product(
                marketplace="mercado_livre",
                external_id="MLB-legacy",
                title="Notebook usado no teste",
                image_url="https://example.com/image.jpg",
                product_url="https://example.com/legacy",
                price=Decimal("100"),
            )
            session.add(legacy_product)
            await session.flush()
            legacy_offer = Offer(
                user_id=user.id,
                product_id=legacy_product.id,
                price_snapshot=Decimal("100"),
                generated_text="Oferta antiga sem snapshot de comissão",
            )
            session.add(legacy_offer)
            await session.flush()

            unestimated_product = Product(
                marketplace="shopee",
                external_id="SHOPEE-legacy",
                title="Produto sem taxa conhecida",
                image_url="https://example.com/image.jpg",
                product_url="https://example.com/unestimated",
                price=Decimal("100"),
            )
            session.add(unestimated_product)
            await session.flush()
            unestimated_offer = Offer(
                user_id=user.id,
                product_id=unestimated_product.id,
                price_snapshot=Decimal("100"),
                generated_text="Oferta sem estimativa",
            )
            session.add(unestimated_offer)
            await session.flush()

            sent_at = datetime.now(UTC)
            session.add_all(
                [
                    Publication(
                        offer_id=offers[0].id,
                        bot_id=bot.id,
                        destination_id=destination.id,
                        text="Oferta",
                        status=PublicationStatus.sent,
                        sent_at=sent_at,
                    ),
                    Publication(
                        offer_id=offers[0].id,
                        bot_id=bot.id,
                        destination_id=destination.id,
                        text="Oferta",
                        status=PublicationStatus.sent,
                        sent_at=sent_at,
                    ),
                    Publication(
                        offer_id=offers[1].id,
                        bot_id=bot.id,
                        destination_id=destination.id,
                        text="Oferta",
                        status=PublicationStatus.sent,
                        sent_at=sent_at,
                    ),
                    WhatsAppPublication(
                        user_id=user.id,
                        account_id=whatsapp_account.id,
                        destination_id=whatsapp_destination.id,
                        offer_id=offers[0].id,
                        group_id="group-123",
                        request_key="dashboard-telegram-duplicate",
                        text="Oferta",
                        status="sent",
                        scheduled_for=sent_at,
                        sent_at=sent_at,
                    ),
                    WhatsAppPublication(
                        user_id=user.id,
                        account_id=whatsapp_account.id,
                        destination_id=whatsapp_destination.id,
                        offer_id=legacy_offer.id,
                        group_id="group-123",
                        request_key="dashboard-legacy",
                        text="Oferta antiga",
                        status="sent",
                        scheduled_for=sent_at,
                        sent_at=sent_at,
                    ),
                    WhatsAppPublication(
                        user_id=user.id,
                        account_id=whatsapp_account.id,
                        destination_id=whatsapp_destination.id,
                        offer_id=unestimated_offer.id,
                        group_id="group-123",
                        request_key="dashboard-no-estimate",
                        text="Oferta sem estimativa",
                        status="sent",
                        scheduled_for=sent_at,
                        sent_at=sent_at,
                    ),
                ]
            )
            await session.commit()

            summary = await dashboard(days=7, user=user, session=session)

        assert summary["publications"] == 6
        assert summary["offers"] == 4
        assert summary["potential_commission"] == Decimal("25.00")
        assert summary["unestimated_offers"] == 1
