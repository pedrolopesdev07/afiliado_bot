"""Allowlisted account context: never serialize ORM objects or credentials wholesale."""
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import func, select

from app.db.base import (
    AutomationSettings,
    LinkImportBatch,
    Offer,
    Product,
    Publication,
    PublicationQueue,
    PublicationStatus,
    TelegramBot,
    TelegramDestination,
)
from app.services.publication_planning import PublicationPolicy
from app.services.queue_diagnostics import diagnose

GUIDE = """OfertaBot: captura produtos, revisa mensagens e publica ofertas no Telegram e WhatsApp.
Mercado Livre: extensão ou links afiliados em lote; links são gerados no portal pelo usuário.
AliExpress: importar CSV completo, revisar produtos, exportar URLs para Batch do portal,
importar retorno com Original URL/Tracking URL, conferir vínculos e gerar anúncios.
Shopee: scanner Affiliate Open API; mineração recorrente é separada da ativação da fila.
Automação: Revisar, Publicação e Ritmo; salvar alterações antes de aprovar.
Fila: respeita pausa, horários de Brasília, limites, prioridade, agendamento e repetição.
Postar agora no Telegram ignora ritmo; envios incertos exigem conferência do canal.
WhatsApp: conectar por QR, sincronizar grupos, configurar limites e habilitar número,
selecionar oferta/grupos, conferir distribuição e enfileirar. Fila independente.
Sugestões de IA são opcionais; texto só é aplicado quando o usuário escolhe.
Não há coleta de cliques, conversões ou receita. Contagens são operacionais.
"""


def documentation():
    root = Path(__file__).resolve().parents[3] / "docs"
    excerpts = []
    for name in ("ALIEXPRESS_LOTES.md", "LINKS_EM_LOTE.md", "AUTOMACAO_OFERTAS.md"):
        path = root / name
        if path.is_file():
            excerpts.append({"document": name, "text": path.read_text(encoding="utf-8")[:4500]})
    return {"guide": GUIDE, "documents": excerpts}


async def telegram_queue(session, user_id, identity=None, limit=40):
    settings = await session.scalar(select(AutomationSettings).where(AutomationSettings.user_id == user_id))
    if settings is None:
        settings = SimpleNamespace(publication_policy={}, enabled=False)
    query = (select(PublicationQueue, Offer, Product, TelegramDestination, TelegramBot)
             .join(Offer, Offer.id == PublicationQueue.offer_id).join(Product, Product.id == Offer.product_id)
             .join(TelegramDestination, TelegramDestination.id == PublicationQueue.destination_id)
             .join(TelegramBot, TelegramBot.id == PublicationQueue.bot_id)
             .where(PublicationQueue.user_id == user_id, Offer.user_id == user_id))
    if identity:
        query = query.where(PublicationQueue.id == identity)
    else:
        query = query.where(PublicationQueue.status.in_(["pending", "processing", "failed"]))
    rows = (await session.execute(query.order_by(PublicationQueue.priority.desc(), PublicationQueue.created_at).limit(limit))).all()
    policy = PublicationPolicy.model_validate(settings.publication_policy or {})
    batches = {b.id: b for b in (await session.scalars(select(LinkImportBatch).where(LinkImportBatch.user_id == user_id))).all()}
    history = (await session.execute(select(Publication.destination_id, Publication.bot_id, Publication.sent_at,
        Product.marketplace, Product.external_id).join(Offer, Offer.id == Publication.offer_id)
        .join(Product, Product.id == Offer.product_id).where(Offer.user_id == user_id,
        Publication.status == PublicationStatus.sent, Publication.sent_at >= datetime.now(UTC) - timedelta(days=366)))).all()
    processing_bots = set((await session.scalars(select(PublicationQueue.bot_id).where(
        PublicationQueue.user_id == user_id, PublicationQueue.status == "processing"))).all())
    result = []
    for q, offer, product, dest, bot in rows:
        diagnostic = diagnose(q, batches.get(q.link_batch_id) if q.link_batch_id else settings, policy, bot, dest, history, product)
        if q.status == "pending" and q.bot_id in processing_bots:
            diagnostic = {"delay_reason": "bot_has_unresolved_delivery", "eligible_at": None}
        result.append({"id": q.id, "offer_id": offer.id, "title": product.title, "status": q.status,
                       "destination": dest.name, "bot": bot.name, "scheduled_for": q.scheduled_for,
                       "message": (offer.edited_text or offer.generated_text)[:1024], **diagnostic})
    return result


async def operational_metrics(session, user_id):
    since = datetime.now(UTC) - timedelta(days=30)
    rows = (await session.execute(select(Product.marketplace, Publication.status, func.count(Publication.id))
        .join(Offer, Offer.id == Publication.offer_id).join(Product, Product.id == Offer.product_id)
        .where(Offer.user_id == user_id, Publication.created_at >= since)
        .group_by(Product.marketplace, Publication.status))).all()
    counts = (await session.execute(select(PublicationQueue.status, func.count(PublicationQueue.id))
        .where(PublicationQueue.user_id == user_id).group_by(PublicationQueue.status))).all()
    return {"since": since, "telegram_publications_30d": [{"marketplace": m, "status": s, "count": c} for m, s, c in rows],
            "telegram_queue_counts": dict(counts), "clicks": None, "conversions": None, "revenue": None}
