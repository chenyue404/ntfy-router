#!/usr/bin/env python3
"""Forward new NTFY messages to Telegram and/or Pushbullet."""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import sys
import time
from typing import Iterable
from urllib.parse import urlparse

import requests

LOG = logging.getLogger("ntfy-router")
URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,!?;:)]}，。！？；：）】》」』”’"


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def extract_urls(text: str, max_urls: int) -> list[str]:
    """Extract unique HTTP(S) URLs while trimming common trailing punctuation."""
    found: list[str] = []
    seen: set[str] = set()
    for match in URL_RE.findall(text):
        url = match.rstrip(TRAILING_PUNCTUATION)
        if url and url not in seen:
            parsed = urlparse(url)
            if parsed.scheme in {"http", "https"} and parsed.netloc:
                seen.add(url)
                found.append(url)
        if len(found) >= max_urls:
            break
    return found


def message_title(text: str, urls: Iterable[str]) -> str:
    remainder = text
    for url in urls:
        remainder = remainder.replace(url, " ")
    return " ".join(remainder.split())[:250]


def build_push_payload(
    push_type: str,
    *,
    title: str = "",
    body: str = "",
    url: str = "",
    device_iden: str = "",
) -> dict[str, str]:
    """Build the JSON payload for a Pushbullet push."""
    data: dict[str, str] = {"type": push_type}
    if title:
        data["title"] = title
    if body:
        data["body"] = body
    if url:
        data["url"] = url
    if device_iden:
        data["device_iden"] = device_iden
    return data


class Forwarder:
    def __init__(self) -> None:
        self.ntfy_url = required("NTFY_URL").rstrip("/")
        self.ntfy_topic = required("NTFY_TOPIC")
        self.ntfy_username = required("NTFY_USERNAME")
        self.ntfy_password = required("NTFY_PASSWORD")
        self.telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        self.pushbullet_token = os.getenv("PUSHBULLET_ACCESS_TOKEN", "").strip()
        self.pushbullet_device_iden = os.getenv("PUSHBULLET_DEVICE_IDEN", "").strip()
        self.route_links_telegram = env_bool("ROUTE_LINKS_TO_TELEGRAM", True)
        self.route_links_pushbullet = env_bool("ROUTE_LINKS_TO_PUSHBULLET", True)
        self.route_text_pushbullet = env_bool("ROUTE_TEXT_TO_PUSHBULLET", True)
        self.max_urls = max(1, int(os.getenv("MAX_URLS_PER_MESSAGE", "5")))
        self.reconnect_seconds = max(1, int(os.getenv("RECONNECT_SECONDS", "5")))
        self.request_timeout = max(5, int(os.getenv("REQUEST_TIMEOUT_SECONDS", "20")))
        self.session = requests.Session()
        self.session.auth = (self.ntfy_username, self.ntfy_password)
        self.running = True

        if self.route_links_telegram and not (self.telegram_token and self.telegram_chat_id):
            raise RuntimeError("Telegram routing is enabled but Telegram credentials are missing")
        if (self.route_links_pushbullet or self.route_text_pushbullet) and not self.pushbullet_token:
            raise RuntimeError("Pushbullet routing is enabled but PUSHBULLET_ACCESS_TOKEN is missing")

    def stop(self, *_: object) -> None:
        self.running = False

    def stream_url(self) -> str:
        return f"{self.ntfy_url}/{self.ntfy_topic}/json"

    def send_telegram(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
        try:
            response = requests.post(
                url,
                json={"chat_id": self.telegram_chat_id, "text": text, "disable_web_page_preview": False},
                timeout=self.request_timeout,
            )
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = exc.response.text[:500] if exc.response is not None else "no response body"
            raise RuntimeError(f"Telegram API HTTP {exc.response.status_code if exc.response is not None else '?'}: {detail}") from None
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram API rejected message: {payload.get('description', 'unknown error')}")

    def send_pushbullet(self, *, push_type: str, title: str = "", body: str = "", url: str = "") -> None:
        data = build_push_payload(
            push_type,
            title=title,
            body=body,
            url=url,
            device_iden=self.pushbullet_device_iden,
        )
        try:
            response = requests.post(
                "https://api.pushbullet.com/v2/pushes",
                json=data,
                headers={"Access-Token": self.pushbullet_token},
                timeout=self.request_timeout,
            )
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = exc.response.text[:500] if exc.response is not None else "no response body"
            raise RuntimeError(f"Pushbullet API HTTP {exc.response.status_code if exc.response is not None else '?'}: {detail}") from None

    def handle_message(self, event: dict) -> None:
        text = event.get("message")
        if not isinstance(text, str) or not text.strip():
            LOG.info("Ignoring empty or non-text NTFY message")
            return

        urls = extract_urls(text, self.max_urls)
        message_id = event.get("id", "unknown")
        LOG.info("Received message id=%s; urls=%d", message_id, len(urls))

        if urls:
            if self.route_links_telegram:
                try:
                    self.send_telegram(text)
                    LOG.info("Telegram: forwarded message id=%s", message_id)
                except Exception as exc:
                    LOG.error("Telegram forwarding failed for message id=%s (%s: %s)", message_id, type(exc).__name__, exc)

            if self.route_links_pushbullet:
                title = message_title(text, urls) or "Saved link"
                for link in urls:
                    try:
                        self.send_pushbullet(push_type="link", title=title, url=link)
                        LOG.info("Pushbullet: forwarded link from message id=%s", message_id)
                    except Exception as exc:
                        LOG.error("Pushbullet forwarding failed for message id=%s (%s: %s)", message_id, type(exc).__name__, exc)
        elif self.route_text_pushbullet:
            try:
                self.send_pushbullet(push_type="note", title="Shared text", body=text)
                LOG.info("Pushbullet: forwarded text message id=%s", message_id)
            except Exception as exc:
                LOG.error("Pushbullet forwarding failed for message id=%s (%s: %s)", message_id, type(exc).__name__, exc)

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        LOG.info("Starting NTFY router; topic=%s", self.ntfy_topic)
        LOG.info("History replay is disabled: only messages arriving after connection are handled")

        while self.running:
            try:
                with self.session.get(
                    self.stream_url(),
                    stream=True,
                    timeout=(10, None),
                    headers={"Accept": "application/x-ndjson"},
                ) as response:
                    response.raise_for_status()
                    LOG.info("Connected to NTFY stream")
                    for raw_line in response.iter_lines(decode_unicode=True):
                        if not self.running:
                            break
                        if not raw_line:
                            continue
                        try:
                            event = json.loads(raw_line)
                        except (ValueError, TypeError):
                            LOG.warning("Ignoring malformed NTFY stream line")
                            continue
                        if event.get("event") == "message":
                            self.handle_message(event)
                        elif event.get("event") == "error":
                            LOG.warning("NTFY stream error event: %s", event.get("message", "unknown"))
            except requests.RequestException as exc:
                LOG.warning("NTFY connection error: %s", exc)
            except Exception:
                LOG.exception("Unexpected stream processing error")

            if self.running:
                LOG.info("Reconnecting to NTFY in %s seconds", self.reconnect_seconds)
                time.sleep(self.reconnect_seconds)

        LOG.info("NTFY router stopped")


def configure_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )


def main() -> int:
    configure_logging()
    try:
        Forwarder().run()
    except Exception as exc:
        LOG.error("Startup failed: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
