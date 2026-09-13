import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

from app.services.publication_planning import PublicationPolicy
from app.services.queue_diagnostics import diagnose


class QueueDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 9, 9, 15, tzinfo=UTC)
        self.q = NS(status="pending", expires_at=None, created_at=self.now,
                    scheduled_for=None, available_at=self.now, destination_id=1, bot_id=2)
        self.settings = NS(enabled=True, run_all_day=True, scheduled_send_enabled=False,
                           minimum_interval_minutes=15, maximum_interval_minutes=15,
                           hourly_limit=10, repeat_block_days=30)
        self.policy = PublicationPolicy()
        self.history = []

    def result(self):
        return diagnose(self.q, self.settings, self.policy, NS(active=True),
                        NS(active=True, bot_can_post=True), self.history,
                        NS(marketplace="shopee", external_id="p"), self.now)

    def test_ready_paused_and_future(self):
        self.assertEqual(self.result()["delay_reason"], "ready")
        self.settings.enabled = False
        self.assertEqual(self.result()["delay_reason"], "paused")
        self.settings.enabled = True
        self.q.scheduled_for = self.now + timedelta(days=1)
        self.assertEqual(self.result()["eligible_at"], self.q.scheduled_for)

    def test_expiration_precedes_pause(self):
        self.settings.enabled = False
        self.q.expires_at = self.now
        self.assertEqual(self.result()["delay_reason"], "expired")

    def test_group_rhythm_and_duplicate(self):
        self.history = [NS(destination_id=1, bot_id=2, sent_at=self.now - timedelta(minutes=5),
                           marketplace="shopee", external_id="p")]
        self.assertEqual(self.result()["eligible_at"], self.now + timedelta(minutes=10))
        self.history[0].sent_at = self.now - timedelta(hours=2)
        self.assertEqual(self.result()["delay_reason"], "duplicate")

    def test_daily_and_weekday(self):
        self.policy.allowed_weekdays = [0]
        self.assertEqual(self.result()["delay_reason"], "weekday")
        self.policy.allowed_weekdays = list(range(7))
        self.policy.daily_limit = 1
        self.history = [NS(destination_id=9, bot_id=2, sent_at=self.now - timedelta(hours=2),
                           marketplace="shopee", external_id="other")]
        self.assertEqual(self.result()["delay_reason"], "daily")
