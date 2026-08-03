#!/usr/bin/env python3
"""
Webot EU Open API WebSocket test script.

Setup:
    python3 -m pip install -r requirements.txt
    cp .env.example .env   # then fill in API_KEY / API_SECRET for the private stream

Examples:
    # Public stream: subscribe to depth and trades, run for 60s.
    python3 test_ws_openapi.py --scope public

    # Public stream against a single topic, with raw message dump.
    python3 test_ws_openapi.py --scope public --topic DEPTH --raw

    # Private stream (needs API_KEY/API_SECRET valid for the target host).
    python3 test_ws_openapi.py --scope private

    # Behind a TLS-inspecting proxy that presents its own certificate.
    python3 test_ws_openapi.py --scope public --insecure

  Public  /wsPub  no auth. Topics: TRADE, DEPTH (DEPTH takes `limit`, 1-100).
  Private /ws     auth via query args key + timestamp + signature. The signed
                  string is "/ws?" + ascii-sorted query + "websocket_auth",
                  HMAC-SHA256 with the API secret, hex encoded. Verified
                  against the doc's worked example in test_signature().
                  Topics: ORDER, FILL, BALANCE (BALANCE takes no symbol).
  Heartbeat       server sends {"op":"PING","timestamp":<ms>} every 15s; the
                  client must reply {"op":"PONG","timestamp":<latest ms>}. The
                  server closes the connection after 3 unanswered PINGs and
                  sends {"op":"CLOSE","timestamp":<ms>}.
  Limits          up to 10 connections per IP.

EU currently lists BTC_USDC only, so BTC_USDT returns INVALID_SYMBOL.
"""

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import ssl
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import websockets

DEFAULT_WS_BASE = "wss://ws.webotexchange.com"
DEFAULT_SYMBOL = "BTC_USDC"
PUBLIC_PATH = "/wsPub"
PRIVATE_PATH = "/ws"
PUBLIC_TOPICS = ("DEPTH", "TRADE")
PRIVATE_TOPICS = ("ORDER", "FILL", "BALANCE")
SYMBOLLESS_TOPICS = ("BALANCE",)
AUTH_SUFFIX = "websocket_auth"
DEFAULT_DEPTH_LIMIT = 5
MAX_CONNECTIONS_PER_IP = 10
BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding exported variables."""
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def build_ssl_context(insecure: bool) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def sign(api_secret: str, message: str) -> str:
    return hmac.new(
        api_secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def private_signature(api_secret: str, api_key: str, timestamp: int) -> str:
    """HMAC-SHA256 over "/ws?" + sorted query + "websocket_auth", hex encoded."""
    params = {"key": api_key, "timestamp": timestamp}
    query = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return sign(api_secret, f"{PRIVATE_PATH}?{query}{AUTH_SUFFIX}")


def build_private_url(ws_base: str, api_key: str, api_secret: str) -> str:
    timestamp = int(time.time() * 1000)
    signature = private_signature(api_secret, api_key, timestamp)
    query = urlencode({"key": api_key, "timestamp": timestamp, "signature": signature})
    return f"{ws_base}{PRIVATE_PATH}?{query}"


def test_signature() -> bool:
    """Check the signing routine against the worked example in the official doc."""
    expected = "3e901247350e744353f4a7a479fd67181184a627b119352ec1b7a432925e772c"
    actual = private_signature(
        "NFqv4MB3hB0SOiEsJNDP9e0jDdKPWbDqS_Z1dbU4",
        "OElNn5D_Frnf5MR0ChjYdG7PunK0AOgHTvevwzWS",
        1655896754515,
    )
    ok = actual == expected
    print(f"signature self-test: {'PASS' if ok else 'FAIL'}")
    if not ok:
        print(f"  expected {expected}")
        print(f"  actual   {actual}")
    return ok


def build_subscriptions(
    topics: List[str], symbol: str, depth_limit: int
) -> List[Dict[str, Any]]:
    subscriptions = []
    for topic in topics:
        payload: Dict[str, Any] = {"op": "SUBSCRIBE", "topic": topic}
        if topic not in SYMBOLLESS_TOPICS:
            payload["symbol"] = symbol
        if topic == "DEPTH":
            payload["limit"] = depth_limit
        subscriptions.append(payload)
    return subscriptions


class WsTester:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.ssl_context = build_ssl_context(args.insecure)
        self.counts: Counter = Counter()
        self.errors: List[str] = []
        self.subscribed: List[str] = []
        self.first_payload: Dict[str, Any] = {}
        self.pings = 0

    def log(self, message: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)

    async def run(self) -> bool:
        subscriptions = build_subscriptions(
            self.args.topics, self.args.symbol, self.args.depth_limit
        )
        if self.args.scope == "public":
            url = f"{self.args.ws_base}{PUBLIC_PATH}"
        else:
            api_key = os.environ.get("API_KEY", "")
            api_secret = os.environ.get("API_SECRET", "")
            if not api_key or not api_secret:
                self.log("FAIL API_KEY and API_SECRET are required for the private stream")
                return False
            url = build_private_url(self.args.ws_base, api_key, api_secret)

        self.log(f"connecting {url.split('?')[0]} scope={self.args.scope}")
        try:
            async with websockets.connect(
                url, additional_headers={}, ssl=self.ssl_context, open_timeout=15
            ) as ws:
                self.log(f"connected client-uuid={ws.response.headers.get('client-uuid', '-')}")
                for payload in subscriptions:
                    self.log(f"send {json.dumps(payload)}")
                    await ws.send(json.dumps(payload))
                await self._consume(ws)
        except websockets.InvalidStatus as exc:
            self.log(f"FAIL handshake rejected: HTTP {exc.response.status_code}")
            # The upgrade response carries an empty body, but the same URL over
            # plain HTTPS returns the JSON reason (e.g. INVALID_APIKEY).
            reason = self._fetch_reject_reason(url)
            if reason:
                self.log(f"     reason: {reason[:300]}")
            return False
        except Exception as exc:
            self.log(f"FAIL {type(exc).__name__}: {exc}")
            return False

        return self._report()

    def _fetch_reject_reason(self, ws_url: str) -> str:
        import urllib.request

        http_url = ws_url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)
        # Cloudflare rejects the default urllib User-Agent with a 403.
        request = urllib.request.Request(http_url, headers={"User-Agent": BROWSER_UA})
        try:
            with urllib.request.urlopen(
                request, timeout=10, context=self.ssl_context
            ) as response:
                return response.read().decode("utf-8", "replace").strip()
        except urllib.error.HTTPError as exc:
            return exc.read().decode("utf-8", "replace").strip() or f"HTTP {exc.code}"
        except Exception as exc:
            return f"could not read reason: {type(exc).__name__}: {exc}"

    async def _consume(self, ws: Any) -> None:
        loop = asyncio.get_event_loop()
        deadline = loop.time() + self.args.duration
        while loop.time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=deadline - loop.time())
            except asyncio.TimeoutError:
                break
            except websockets.ConnectionClosed as exc:
                self.errors.append(f"connection closed early: {exc}")
                break

            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            if self.args.raw:
                self.log(f"recv {raw[:400]}")

            try:
                message = json.loads(raw)
            except ValueError:
                self.errors.append(f"non-JSON frame: {raw[:120]}")
                continue

            await self._handle(ws, message)

    async def _handle(self, ws: Any, message: Dict[str, Any]) -> None:
        op = message.get("op")
        if op == "PING":
            self.pings += 1
            await ws.send(json.dumps({"op": "PONG", "timestamp": int(time.time() * 1000)}))
            if not self.args.raw:
                self.log(f"heartbeat PING -> PONG (#{self.pings})")
            return
        if op == "CLOSE":
            # The server sends this after 3 unanswered PINGs.
            self.errors.append("server sent CLOSE (heartbeat not acknowledged)")
            self.log("CLOSE received from server")
            return

        msg_type = message.get("type")
        if msg_type == "SUBSCRIBED":
            label = f"{message.get('topic')}:{message.get('symbol') or '-'}"
            self.subscribed.append(label)
            self.log(f"SUBSCRIBED {label}")
            return
        if msg_type == "ERROR":
            error = f"{message.get('code')}: {message.get('message')}"
            self.errors.append(error)
            self.log(f"ERROR {error}")
            return

        topic = message.get("topic")
        if topic:
            self.counts[topic] += 1
            if topic not in self.first_payload:
                self.first_payload[topic] = message
                if not self.args.raw:
                    self.log(f"first {topic} payload: {json.dumps(message)[:300]}")
            return

        self.errors.append(f"unrecognized frame: {json.dumps(message)[:160]}")

    def _report(self) -> bool:
        print("\n" + "=" * 60)
        print(f"scope       : {self.args.scope}")
        print(f"symbol      : {self.args.symbol}")
        print(f"subscribed  : {', '.join(self.subscribed) or 'none'}")
        print(f"heartbeats  : {self.pings}")
        for topic in self.args.topics:
            print(f"  {topic:<8} messages: {self.counts.get(topic, 0)}")
        if self.errors:
            print(f"errors      : {len(self.errors)}")
            for error in self.errors[:10]:
                print(f"  - {error}")
        print("=" * 60)

        expected = len(self.args.topics)
        passed = len(self.subscribed) == expected and not self.errors
        print("RESULT: PASS" if passed else "RESULT: FAIL")
        return passed


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Webot EU Open API WebSocket test")
    parser.add_argument("--scope", choices=["public", "private"], default="public")
    parser.add_argument("--ws-base", default=os.environ.get("WS_BASE_URL", DEFAULT_WS_BASE))
    parser.add_argument("--symbol", default=os.environ.get("SYMBOL", DEFAULT_SYMBOL))
    parser.add_argument(
        "--topic",
        action="append",
        dest="topics",
        help=f"Repeatable. Public defaults to {'/'.join(PUBLIC_TOPICS)}, "
        f"private to {'/'.join(PRIVATE_TOPICS)}.",
    )
    parser.add_argument(
        "--depth-limit", type=int, default=DEFAULT_DEPTH_LIMIT, help="DEPTH levels, 1-100"
    )
    parser.add_argument("--duration", type=float, default=60.0, help="Seconds to listen")
    parser.add_argument("--raw", action="store_true", help="Print every frame received")
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Skip TLS verification. Needed behind a TLS-inspecting proxy.",
    )
    args = parser.parse_args(argv)
    if not args.topics:
        args.topics = list(PUBLIC_TOPICS if args.scope == "public" else PRIVATE_TOPICS)
    if not 1 <= args.depth_limit <= 100:
        parser.error("--depth-limit must be between 1 and 100")
    return args


def main() -> int:
    load_dotenv(Path(__file__).with_name(".env"))
    args = parse_args()
    if not test_signature():
        return 1
    ok = asyncio.run(WsTester(args).run())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
