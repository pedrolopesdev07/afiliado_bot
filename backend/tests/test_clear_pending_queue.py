import unittest
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
import test_whatsapp as fixtures

from app.api.v1.offer_workflow import ClearPendingQueue, clear_failed_queue, clear_pending_queue, clear_uncertain_queue
from app.db.base import PublicationQueue, TelegramBot, TelegramDestination, WhatsAppPublication


@pytest.mark.parametrize('payload', [{}, {'all_pending': True, 'items': [{'channel': 'telegram', 'id': str(uuid4())}]}])
def test_requires_unambiguous_scope(payload):
    with pytest.raises(ValidationError):
        ClearPendingQueue(**payload)


class ClearPendingTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.WorkflowTests.asyncSetUp
    asyncTearDown = fixtures.WorkflowTests.asyncTearDown

    async def test_bulk_clear_is_scoped_by_owner_channel_selection_and_status(self):
        async with self.sessions() as session:
            bot = TelegramBot(user_id=self.user.id, name='Test', telegram_id='clear-test', token_encrypted='unused')
            session.add(bot)
            await session.flush()
            dest = TelegramDestination(user_id=self.user.id, bot_id=bot.id, name='Group', chat_id='clear-test', destination_type='group')
            session.add(dest)
            await session.flush()
            rows = []
            for channel, model in [('telegram', PublicationQueue), ('whatsapp', WhatsAppPublication)]:
                for status in ['pending', 'pending', 'processing', 'completed' if channel == 'telegram' else 'sent', 'failed', 'cancelled']:
                    fields = dict(bot_id=bot.id, destination_id=dest.id, available_at=datetime.now(UTC)) if channel == 'telegram' else dict(account_id=self.account.id, destination_id=self.dest.id, text='Test', group_id=self.dest.group_id, request_key=str(uuid4()))
                    row = model(user_id=self.user.id, offer_id=self.offer.id, status=status, scheduled_for=datetime.now(UTC) + timedelta(days=1), **fields)
                    session.add(row)
                    rows.append((channel, row, status))
            await session.commit()
            assert await clear_pending_queue(ClearPendingQueue(all_pending=True), self.other, session) == {'cleared': 0}
            channel, selected, _ = rows[0]
            wrong_channel = ClearPendingQueue(items=[{'channel': 'whatsapp', 'id': selected.id}])
            assert await clear_pending_queue(wrong_channel, self.user, session) == {'cleared': 0}
            selection = ClearPendingQueue(items=[{'channel': channel, 'id': selected.id}])
            assert await clear_pending_queue(selection, self.user, session) == {'cleared': 1}
            for _, row, original in rows:
                await session.refresh(row)
                assert row.status == ('cancelled' if row.id == selected.id else original)
            assert await clear_pending_queue(ClearPendingQueue(all_pending=True), self.user, session) == {'cleared': 3}
            for _, row, original in rows:
                await session.refresh(row)
                assert row.status == ('cancelled' if original == 'pending' else original)
            assert await clear_pending_queue(ClearPendingQueue(all_pending=True), self.user, session) == {'cleared': 0}
            assert await clear_failed_queue(self.other, session) == {'cleared': 0}
            assert await clear_failed_queue(self.user, session) == {'cleared': 2}
            for _, row, original in rows:
                await session.refresh(row)
                assert row.status == ('cancelled' if original in ('pending', 'failed') else original)
            assert await clear_failed_queue(self.user, session) == {'cleared': 0}

    async def test_clear_uncertain_preserves_recent_attempts_and_owner(self):
        async with self.sessions() as session:
            rows = []
            for age in (1, 6):
                row = WhatsAppPublication(user_id=self.user.id, offer_id=self.offer.id,
                    account_id=self.account.id, destination_id=self.dest.id,
                    text="Test", group_id=self.dest.group_id, request_key=str(uuid4()),
                    status="processing", started_at=datetime.now(UTC) - timedelta(minutes=age),
                    scheduled_for=datetime.now(UTC))
                session.add(row)
                rows.append(row)
            await session.commit()
            assert await clear_uncertain_queue(self.other, session) == {"cleared": 0}
            assert await clear_uncertain_queue(self.user, session) == {"cleared": 1}
            for row, expected in zip(rows, ("processing", "cancelled")):
                await session.refresh(row)
                assert row.status == expected
            assert "incerto" in rows[1].error
            assert await clear_uncertain_queue(self.user, session) == {"cleared": 0}
