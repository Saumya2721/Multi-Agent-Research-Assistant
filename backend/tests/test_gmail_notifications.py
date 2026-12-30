"""Unit tests for GmailNotificationChannel and NotificationDispatcher."""

from __future__ import annotations

import base64
import unittest
from unittest.mock import MagicMock, patch

from backend.services.notifications import (
    GmailNotificationChannel,
    InAppNotificationChannel,
    NotificationDispatcher,
)


class TestGmailNotifications(unittest.TestCase):
    def test_gmail_channel_exchanges_token_and_sends_message(self) -> None:
        channel = GmailNotificationChannel(
            sender_email="sender@example.com",
            client_id="cid",
            client_secret="csecret",
            refresh_token="rtok",
            email_resolver=lambda uid: "reader@example.com",
        )
        token_resp = MagicMock()
        token_resp.json.return_value = {"access_token": "tok-123"}
        token_resp.raise_for_status.return_value = None

        send_resp = MagicMock()
        send_resp.raise_for_status.return_value = None

        update = {
            "id": "upd-1",
            "should_notify": True,
            "summary": "Update detected: 1 new paper(s).",
            "new_papers": [{"title": "New RAG Study"}],
            "disagreements": [],
        }

        with patch("backend.services.notifications.requests.post", side_effect=[token_resp, send_resp]) as mock_post:
            dispatcher = NotificationDispatcher(channels=[InAppNotificationChannel(), channel])
            sent = dispatcher.dispatch("user-1", update)

        self.assertEqual(sent, ["in_app", "gmail"])
        self.assertEqual(mock_post.call_count, 2)
        raw_b64 = mock_post.call_args_list[1].kwargs["json"]["raw"]
        decoded = base64.urlsafe_b64decode(raw_b64.encode("ascii")).decode("utf-8")
        self.assertIn("To: reader@example.com", decoded)
        self.assertIn("New RAG Study", decoded)

    def test_gmail_skips_when_no_notify_or_unconfigured(self) -> None:
        unconf = GmailNotificationChannel(sender_email="", client_id="", client_secret="", refresh_token="")
        self.assertFalse(unconf.is_configured)
        self.assertFalse(unconf.deliver("u1", {"should_notify": True}))
        self.assertFalse(
            NotificationDispatcher(channels=[InAppNotificationChannel()]).dispatch(
                "u1", {"should_notify": False}
            )
        )


if __name__ == "__main__":
    unittest.main()
