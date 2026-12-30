"""Notification delivery abstraction for Sprint 2 Updates Feed (In-App + optional Gmail API)."""

from __future__ import annotations

import base64
from email.message import EmailMessage
import logging
from typing import Any, Callable, Protocol

import requests

from backend.core.config import backend_config

logger = logging.getLogger(__name__)


class NotificationChannel(Protocol):
    name: str

    def deliver(self, user_id: str, update: dict[str, Any]) -> bool: ...


class InAppNotificationChannel:
    """Default zero-infra channel: updates are already persisted in the Updates Feed."""

    name = "in_app"

    def deliver(self, user_id: str, update: dict[str, Any]) -> bool:
        if not update.get("should_notify"):
            return False
        logger.info(
            "In-app update delivered user_id=%s update_id=%s summary=%s",
            user_id,
            update.get("id"),
            str(update.get("summary", ""))[:120],
        )
        return True


_SUPABASE_CLIENT: Any = None


def _get_supabase_client() -> Any:
    global _SUPABASE_CLIENT
    if _SUPABASE_CLIENT is None:
        from supabase import create_client

        _SUPABASE_CLIENT = create_client(
            backend_config.supabase_url,
            backend_config.supabase_service_role_key,
        )
    return _SUPABASE_CLIENT


def _default_email_resolver(user_id: str) -> str | None:
    if not backend_config.supabase_configured:
        return None
    try:
        client = _get_supabase_client()
        resp = client.table("profiles").select("email").eq("id", user_id).limit(1).execute()
        if resp.data and resp.data[0].get("email"):
            return str(resp.data[0]["email"]).strip()
    except Exception as exc:
        logger.warning("Failed to resolve recipient email for user_id=%s: %s", user_id, exc)
    return None


class GmailNotificationChannel:
    """Sends objective change alerts via Gmail API using an OAuth 2.0 refresh token."""

    name = "gmail"

    def __init__(
        self,
        *,
        sender_email: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        refresh_token: str | None = None,
        email_resolver: Callable[[str], str | None] | None = None,
        timeout: int = 10,
    ) -> None:
        self.sender_email = sender_email if sender_email is not None else backend_config.gmail_sender_email
        self.client_id = client_id if client_id is not None else backend_config.gmail_client_id
        self.client_secret = client_secret if client_secret is not None else backend_config.gmail_client_secret
        self.refresh_token = refresh_token if refresh_token is not None else backend_config.gmail_refresh_token
        self.email_resolver = email_resolver or _default_email_resolver
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.sender_email and self.client_id and self.client_secret and self.refresh_token)

    def _get_access_token(self) -> str:
        resp = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=self.timeout,
        )
        resp.raise_for_status()
        token = resp.json().get("access_token")
        if not token:
            raise RuntimeError("Google OAuth token response did not include access_token.")
        return str(token)

    def _build_raw_message(self, recipient: str, update: dict[str, Any]) -> str:
        msg = EmailMessage()
        msg["From"] = self.sender_email
        msg["To"] = recipient
        summary = str(update.get("summary") or "New research update detected.")
        msg["Subject"] = f"[Research Assistant] {summary[:90]}"

        lines = [summary, ""]
        new_papers = update.get("new_papers") or []
        if new_papers:
            lines.append("New papers:")
            for p in new_papers[:10]:
                lines.append(f"- {p.get('title', 'Untitled')}")
            lines.append("")
        disagreements = update.get("disagreements") or []
        if disagreements:
            lines.append("Disagreements / contradictions:")
            for d in disagreements[:5]:
                lines.append(f"- {d}")
            lines.append("")
        lines.append(f"Open dashboard: {backend_config.frontend_url}")
        msg.set_content("\n".join(lines))
        return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

    def deliver(self, user_id: str, update: dict[str, Any]) -> bool:
        if not update.get("should_notify") or not self.is_configured:
            return False
        recipient = self.email_resolver(user_id)
        if not recipient:
            logger.warning("Skipping Gmail alert: no recipient email for user_id=%s", user_id)
            return False

        access_token = self._get_access_token()
        raw = self._build_raw_message(recipient, update)
        resp = requests.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={"raw": raw},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        logger.info("Gmail alert sent user_id=%s update_id=%s", user_id, update.get("id"))
        return True


def build_default_channels() -> list[NotificationChannel]:
    channels: list[NotificationChannel] = [InAppNotificationChannel()]
    if backend_config.enable_gmail_alerts:
        gmail = GmailNotificationChannel()
        if gmail.is_configured:
            channels.append(gmail)
    return channels


class NotificationDispatcher:
    """Dispatches material updates across configured channels with idempotency checks."""

    def __init__(self, channels: list[NotificationChannel] | None = None) -> None:
        self.channels = channels if channels is not None else build_default_channels()

    def dispatch(self, user_id: str, update: dict[str, Any]) -> list[str]:
        if not update.get("should_notify"):
            return []
        if update.get("notification_sent_at"):
            return []
        sent: list[str] = []
        for channel in self.channels:
            try:
                if channel.deliver(user_id, update):
                    sent.append(channel.name)
            except Exception as exc:
                logger.warning("Notification channel %s failed: %s", channel.name, exc)
        return sent
