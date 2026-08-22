#!/usr/bin/env python3
"""SMS2Desktop: a small, LAN-only SmsForwarder webhook receiver.

The process deliberately has no main window, tray icon, database, account, or
authentication layer. It listens on one explicitly selected IPv4 address and
shows incoming messages as notification cards.
"""

from __future__ import annotations

import argparse
import datetime as dt
import errno
import hashlib
import ipaddress
import json
import logging
import logging.handlers
import os
import queue
import re
import signal
import socket
import sys
import threading
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlsplit


APP_NAME = "SMS2Desktop"
DEFAULT_HOST = "auto"
DEFAULT_PORT = 8787
MAX_BODY_BYTES = 64 * 1024
MAX_QUEUE_SIZE = 100
DEDUPLICATION_SECONDS = 30.0
MAX_DISPLAY_CHARS = 2_000
# Keep the bottom action row above the macOS Dock when it is visible.
MACOS_DOCK_SAFE_MARGIN = 96


def default_log_path(platform_name: str | None = None) -> Path:
    """Return the platform-appropriate log path."""

    current_platform = platform_name or sys.platform
    if current_platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / APP_NAME / "SMS2Desktop.log"
        return Path.home() / "AppData" / "Local" / APP_NAME / "SMS2Desktop.log"
    if current_platform == "darwin":
        return Path.home() / "Library" / "Logs" / "SMS2Desktop.log"
    return Path.home() / ".local" / "state" / APP_NAME / "SMS2Desktop.log"


LOG_PATH = default_log_path()

VERIFICATION_KEYWORD_PATTERN = (
    r"(?<!回复)(验证码|授权码|校验码|检验码|确认码|激活码|动态码|安全码|"
    r"(验证)?代码|校验代码|检验代码|激活代码|确认代码|动态代码|安全代码|"
    r"登入码|认证码|识别码|短信口令|动态密码|交易码|上网密码|动态口令|随机码|"
    r"驗證碼|授權碼|校驗碼|檢驗碼|確認碼|激活碼|動態碼|(驗證)?代碼|"
    r"校驗代碼|檢驗代碼|確認代碼|激活代碼|動態代碼|登入碼|認證碼|識別碼|"
    r"一次性密码|[Cc][Oo][Dd][Ee]|[Vv]erification)"
)
VERIFICATION_CODE_TOKEN_PATTERN = (
    r"(?<![A-Za-z0-9])(?:[0-9]{4,6}|[A-Za-z0-9]{5,6})(?![A-Za-z0-9])"
)
VERIFICATION_CODE_AFTER_SEPARATOR_PATTERN = (
    r"(?:[\s:：=,，、;；.!！?？\-\[\]【】()（）]|是|为|等于|code|is|your|the){0,16}?"
)
VERIFICATION_CODE_BEFORE_SEPARATOR_PATTERN = (
    r"(?:[\s:：=,，、;；.!！?？\-\[\]【】()（）]|是|为|等于|的|您|你|本次|is|your|the){0,16}?"
)
VERIFICATION_CODE_AFTER_RE = re.compile(
    rf"{VERIFICATION_KEYWORD_PATTERN}"
    rf"{VERIFICATION_CODE_AFTER_SEPARATOR_PATTERN}"
    rf"(?P<code>{VERIFICATION_CODE_TOKEN_PATTERN})",
    re.DOTALL,
)
VERIFICATION_CODE_BEFORE_RE = re.compile(
    rf"(?P<code>{VERIFICATION_CODE_TOKEN_PATTERN})"
    rf"{VERIFICATION_CODE_BEFORE_SEPARATOR_PATTERN}"
    rf"{VERIFICATION_KEYWORD_PATTERN}",
    re.DOTALL,
)

LOGGER = logging.getLogger(APP_NAME)

try:
    import tkinter as tk
except ImportError as exc:  # pragma: no cover - depends on the host Python.
    tk = None  # type: ignore[assignment]
    TKINTER_IMPORT_ERROR: BaseException | None = exc
else:
    TKINTER_IMPORT_ERROR = None


class ConfigurationError(ValueError):
    """Raised when the user configuration cannot be used safely."""


class PayloadError(ValueError):
    """Raised when an incoming webhook payload is not usable."""


def extract_verification_code(content: str) -> str | None:
    """Extract a verification code only when it is near an allowed keyword."""

    after_match = VERIFICATION_CODE_AFTER_RE.search(content)
    if after_match is not None:
        code = after_match.group("code")
        if code.casefold() != "subid":
            return code

    before_match = VERIFICATION_CODE_BEFORE_RE.search(content)
    if before_match is not None:
        code = before_match.group("code")
        if code.casefold() != "subid":
            return code

    return None


@dataclass(frozen=True)
class AppConfig:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT


@dataclass(frozen=True)
class SMSMessage:
    sender: str
    content: str
    received_at: str
    title: str = ""
    device_mark: str = ""
    card_slot: str = ""

    @property
    def fingerprint(self) -> str:
        value = "\0".join(
            (self.sender, self.content, self.received_at, self.title)
        )
        return hashlib.sha256(value.encode("utf-8")).hexdigest()


def configure_logging(foreground: bool = False) -> None:
    """Configure file logging without ever logging SMS content."""

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            LOG_PATH,
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
    ]
    if foreground:
        handlers.append(logging.StreamHandler())

    logging.basicConfig(
        level=logging.INFO,
        handlers=handlers,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def load_config(path: Path) -> AppConfig:
    """Load the small JSON configuration file."""

    if not path.exists():
        LOGGER.warning("configuration file not found; using defaults: %s", path)
        return AppConfig()

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"无法读取配置文件 {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigurationError("配置文件必须是 JSON 对象")

    host = raw.get("host", DEFAULT_HOST)
    port = raw.get("port", DEFAULT_PORT)

    if not isinstance(host, str) or not host.strip():
        raise ConfigurationError("host 必须是 \"auto\" 或 IPv4 地址")
    host = host.strip()
    validate_host(host)

    if isinstance(port, bool) or not isinstance(port, int):
        raise ConfigurationError("port 必须是整数")
    validate_port(port)
    return AppConfig(host=host, port=port)


def validate_host(host: str) -> None:
    if host == DEFAULT_HOST:
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ConfigurationError("host 必须是 auto 或 IPv4 地址") from exc
    if address.version != 4:
        raise ConfigurationError("当前版本只支持 IPv4 监听地址")
    if address.is_unspecified:
        raise ConfigurationError("不允许监听 0.0.0.0，请指定具体 IPv4 地址")


def validate_port(port: int) -> None:
    if not 1 <= port <= 65_535:
        raise ConfigurationError("port 必须位于 1 到 65535 之间")


def is_lan_ipv4(value: str) -> bool:
    """Return whether an address is a usable non-loopback LAN IPv4."""

    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if address.version != 4:
        return False
    if (
        address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_multicast
    ):
        return False

    # RFC 1918 private networks are the normal LAN case.  Also accept the
    # shared CGNAT range, which is used by some home networks and VPNs.
    return address.is_private or address in ipaddress.ip_network("100.64.0.0/10")


def discover_lan_ipv4() -> str:
    """Find the IPv4 address used by the current default route.

    UDP connect() only asks the kernel which interface it would use; it does
    not establish a connection or transmit SMS data.
    """

    candidates: list[str] = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))
        candidates.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()

    try:
        host_name = socket.gethostname()
        for info in socket.getaddrinfo(host_name, None, socket.AF_INET):
            candidates.append(info[4][0])
    except OSError:
        pass

    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if is_lan_ipv4(candidate):
            return candidate

    raise ConfigurationError(
        "没有找到有效的局域网 IPv4 地址，请连接 Wi-Fi/网线，或在 config.json 中指定 host"
    )


def resolve_host(configured_host: str) -> str:
    validate_host(configured_host)
    if configured_host == DEFAULT_HOST:
        return discover_lan_ipv4()
    return configured_host


def _first_value(mapping: Mapping[str, Any], key: str) -> str | None:
    value = mapping.get(key)
    if isinstance(value, list):
        value = value[0] if value else None
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def message_from_mapping(mapping: Mapping[str, Any]) -> SMSMessage:
    content = _first_value(mapping, "content")
    if content is None:
        content = _first_value(mapping, "msg")
    if content is None:
        raise PayloadError("缺少 content 字段")

    sender = (
        _first_value(mapping, "from")
        or _first_value(mapping, "sender")
        or "未知来源"
    )
    received_at = (
        _first_value(mapping, "receive_time")
        or dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    )
    return SMSMessage(
        sender=sender,
        content=content,
        received_at=received_at,
        title=_first_value(mapping, "title") or "",
        device_mark=_first_value(mapping, "device_mark") or "",
        card_slot=_first_value(mapping, "card_slot") or "",
    )


def mapping_from_body(content_type: str, body: bytes) -> Mapping[str, Any]:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type == "application/json":
        try:
            value = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PayloadError("JSON 请求体无效") from exc
        if not isinstance(value, dict):
            raise PayloadError("JSON 请求体必须是对象")
        return value

    if media_type == "application/x-www-form-urlencoded":
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PayloadError("表单请求体不是 UTF-8") from exc
        return parse_qs(text, keep_blank_values=True)

    if media_type == "text/plain":
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PayloadError("文本请求体不是 UTF-8") from exc
        return {"content": text}

    raise PayloadError(f"不支持的 Content-Type: {media_type or '未提供'}")


class RecentMessageDeduplicator:
    def __init__(self, ttl_seconds: float = DEDUPLICATION_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def already_seen(self, message: SMSMessage) -> bool:
        now = __import__("time").monotonic()
        with self._lock:
            expired = [
                key for key, timestamp in self._seen.items()
                if now - timestamp > self.ttl_seconds
            ]
            for key in expired:
                self._seen.pop(key, None)

            if message.fingerprint in self._seen:
                return True
            self._seen[message.fingerprint] = now
            return False


class SMS2DesktopHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        request_queue: queue.Queue[SMSMessage],
    ) -> None:
        self.request_queue = request_queue
        self.deduplicator = RecentMessageDeduplicator()
        super().__init__(server_address, SMS2DesktopRequestHandler)


class SMS2DesktopRequestHandler(BaseHTTPRequestHandler):
    server: SMS2DesktopHTTPServer
    protocol_version = "HTTP/1.1"
    server_version = "SMS2Desktop"
    sys_version = ""

    def log_message(self, _format: str, *_args: Any) -> None:
        # Never pass self.path to logging: GET query strings can contain the
        # entire SMS body.
        return

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API.
        parsed = urlsplit(self.path)
        if parsed.path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if parsed.path != "/webhook":
            self._send_error(HTTPStatus.NOT_FOUND, "not found")
            return

        try:
            mapping = parse_qs(parsed.query, keep_blank_values=True)
            self._accept_mapping(mapping)
        except PayloadError as exc:
            LOGGER.warning("GET payload rejected: %s", exc)
            self._send_error(HTTPStatus.BAD_REQUEST, str(exc))

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API.
        parsed = urlsplit(self.path)
        if parsed.path != "/webhook":
            self._send_error(HTTPStatus.NOT_FOUND, "not found")
            return

        length_header = self.headers.get("Content-Length")
        if length_header is None:
            self._send_error(HTTPStatus.LENGTH_REQUIRED, "content-length required")
            return
        try:
            length = int(length_header)
        except ValueError:
            self._send_error(HTTPStatus.BAD_REQUEST, "invalid content-length")
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request too large")
            return

        body = self.rfile.read(length)
        if len(body) != length:
            self._send_error(HTTPStatus.BAD_REQUEST, "incomplete request body")
            return

        try:
            mapping = mapping_from_body(self.headers.get("Content-Type", ""), body)
            self._accept_mapping(mapping)
        except PayloadError as exc:
            LOGGER.warning("POST payload rejected: %s", exc)
            if str(exc).startswith("不支持的 Content-Type"):
                self._send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, str(exc))
            else:
                self._send_error(HTTPStatus.BAD_REQUEST, str(exc))

    def _accept_mapping(self, mapping: Mapping[str, Any]) -> None:
        message = message_from_mapping(mapping)
        if self.server.deduplicator.already_seen(message):
            self._send_json(HTTPStatus.OK, {"ok": True, "duplicate": True})
            return
        try:
            self.server.request_queue.put_nowait(message)
        except queue.Full:
            LOGGER.error("message queue is full")
            self._send_error(HTTPStatus.SERVICE_UNAVAILABLE, "message queue full")
            return
        self._send_json(HTTPStatus.OK, {"ok": True})

    def _send_json(self, status: HTTPStatus, payload: Mapping[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status: HTTPStatus, message: str) -> None:
        self._send_json(status, {"ok": False, "error": message})


@dataclass
class NotificationCard:
    window: Any
    message: SMSMessage
    copy_button: Any


class NotificationManager:
    """Tkinter notification-card manager; all methods run on the Tk thread."""

    def __init__(self, request_queue: queue.Queue[SMSMessage]) -> None:
        if tk is None:
            detail = str(TKINTER_IMPORT_ERROR or "tkinter unavailable")
            raise RuntimeError(
                "当前 Python 没有 Tkinter 支持，请安装 python-tk: " + detail
            )
        self.request_queue = request_queue
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        self.cards: list[NotificationCard] = []
        self.closed = False
        self.root.after(50, self._drain_queue)

    def run(self) -> None:
        self.root.mainloop()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for card in list(self.cards):
            try:
                card.window.destroy()
            except tk.TclError:
                pass
        self.cards.clear()
        try:
            self.root.quit()
        except tk.TclError:
            pass

    def _drain_queue(self) -> None:
        if self.closed:
            return
        for _ in range(20):
            try:
                message = self.request_queue.get_nowait()
            except queue.Empty:
                break
            self._show_card(message)
        self.root.after(50, self._drain_queue)

    def _show_card(self, message: SMSMessage) -> None:
        window = tk.Toplevel(self.root)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-alpha", 0.97)
        except tk.TclError:
            pass
        window.configure(bg="#252525")

        card_frame = tk.Frame(
            window,
            bg="#252525",
            highlightbackground="#505050",
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        card_frame.pack(fill="both", expand=True)

        title = tk.Label(
            card_frame,
            text=f"{message.title or '短信'} · {message.sender}",
            bg="#252525",
            fg="#ffffff",
            anchor="w",
            font=("SF Pro Display", 13, "bold"),
        )
        title.pack(fill="x")

        display_content = message.content
        if len(display_content) > MAX_DISPLAY_CHARS:
            display_content = display_content[:MAX_DISPLAY_CHARS] + "…"
        body = tk.Label(
            card_frame,
            text=display_content,
            bg="#252525",
            fg="#f2f2f2",
            justify="left",
            anchor="w",
            wraplength=350,
            font=("SF Pro Display", 13),
        )
        body.pack(fill="x", pady=(8, 6))

        metadata_parts = [message.received_at]
        if message.device_mark:
            metadata_parts.append(message.device_mark)
        if message.card_slot:
            metadata_parts.append(message.card_slot)
        metadata = tk.Label(
            card_frame,
            text=" · ".join(metadata_parts),
            bg="#252525",
            fg="#a7a7a7",
            anchor="w",
            font=("SF Pro Display", 10),
        )
        metadata.pack(fill="x", pady=(0, 8))

        action_frame = tk.Frame(card_frame, bg="#252525")
        action_frame.pack(fill="x")

        card = NotificationCard(window=window, message=message, copy_button=None)
        copy_button = self._make_action_button(
            action_frame,
            text="复制",
            command=lambda: self._copy(card),
            background="#3a75d6",
            hover_background="#4b88ee",
        )
        card.copy_button = copy_button

        clear_button = self._make_action_button(
            action_frame,
            text="清除",
            command=lambda: self._clear(card),
            background="#555555",
            hover_background="#666666",
        )
        clear_button.pack(side="left", padx=(8, 0))

        window.protocol("WM_DELETE_WINDOW", lambda: self._clear(card))
        self.cards.append(card)
        self._reposition_cards()

    def _make_action_button(
        self,
        parent: Any,
        *,
        text: str,
        command: Any,
        background: str,
        hover_background: str,
    ) -> Any:
        """Create a fully custom button whose text is not themed by Aqua."""

        button = tk.Label(
            parent,
            text=text,
            bg=background,
            fg="#ffffff",
            padx=12,
            pady=5,
            cursor="hand2",
            font=("SF Pro Display", 11),
        )
        button.bind("<Button-1>", lambda _event: command())
        button.bind(
            "<Enter>",
            lambda _event: button.configure(bg=hover_background),
        )
        button.bind(
            "<Leave>",
            lambda _event: button.configure(bg=background),
        )
        button.pack(side="left")
        return button

    def _copy(self, card: NotificationCard) -> None:
        verification_code = extract_verification_code(card.message.content)
        try:
            self.root.clipboard_clear()
            self.root.update()
            if verification_code is None:
                card.copy_button.configure(text="未找到验证码")
                self.root.after(1200, lambda: self._restore_copy_label(card))
                return

            self.root.clipboard_append(verification_code)
            self.root.update()
            card.copy_button.configure(text="已复制")
            self.root.after(2000, lambda: self._clear(card))
        except tk.TclError:
            LOGGER.exception("clipboard operation failed")

    def _restore_copy_label(self, card: NotificationCard) -> None:
        try:
            if card in self.cards:
                card.copy_button.configure(text="复制")
        except tk.TclError:
            pass

    def _clear(self, card: NotificationCard) -> None:
        if card not in self.cards:
            return
        self.cards.remove(card)
        try:
            card.window.destroy()
        except tk.TclError:
            pass
        self._reposition_cards()

    def _get_work_area(self) -> tuple[int, int, int, int]:
        """Return the usable display rectangle, excluding the Windows taskbar."""

        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                work_area = wintypes.RECT()
                spi_get_work_area = 0x0030
                result = ctypes.windll.user32.SystemParametersInfoW(
                    spi_get_work_area,
                    0,
                    ctypes.byref(work_area),
                    0,
                )
                if result:
                    return (
                        work_area.left,
                        work_area.top,
                        work_area.right,
                        work_area.bottom,
                    )
            except (AttributeError, OSError, TypeError):
                pass
        return (0, 0, screen_width, screen_height)

    def _reposition_cards(self) -> None:
        if not self.cards:
            return
        self.root.update_idletasks()
        work_left, _work_top, work_right, work_bottom = self._get_work_area()
        card_width = 390
        right_margin = 24
        bottom_margin = MACOS_DOCK_SAFE_MARGIN if sys.platform == "darwin" else 12
        gap = 12
        bottom = work_bottom - bottom_margin

        for card in reversed(self.cards):
            card.window.update_idletasks()
            height = max(card.window.winfo_reqheight(), 120)
            bottom -= height
            left = max(work_left + right_margin, work_right - right_margin - card_width)
            card.window.geometry(f"{card_width}x{height}+{left}+{bottom}")
            bottom -= gap


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    default_config = Path(__file__).resolve().parent / "config.json"
    parser = argparse.ArgumentParser(description="SMS2Desktop LAN webhook receiver")
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config,
        help="configuration JSON path",
    )
    parser.add_argument("--host", help="override configured host")
    parser.add_argument("--port", type=int, help="override configured port")
    parser.add_argument(
        "--foreground",
        action="store_true",
        help="also write logs to stderr",
    )
    return parser.parse_args(argv)


def install_signal_handlers(manager: NotificationManager) -> None:
    def request_shutdown(_signum: int, _frame: Any) -> None:
        try:
            manager.root.after(0, manager.close)
        except tk.TclError:
            pass

    signal.signal(signal.SIGINT, request_shutdown)
    signal.signal(signal.SIGTERM, request_shutdown)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    configure_logging(args.foreground)
    LOGGER.info("starting %s", APP_NAME)

    try:
        config = load_config(args.config)
        configured_host = args.host or config.host
        configured_port = args.port if args.port is not None else config.port
        validate_host(configured_host)
        validate_port(configured_port)
        resolved_host = resolve_host(configured_host)
    except ConfigurationError as exc:
        LOGGER.error("configuration error: %s", exc)
        return 2

    request_queue: queue.Queue[SMSMessage] = queue.Queue(maxsize=MAX_QUEUE_SIZE)
    try:
        manager = NotificationManager(request_queue)
    except Exception as exc:
        LOGGER.error("Tkinter startup error: %s", exc)
        LOGGER.debug("Tkinter traceback", exc_info=True)
        return 3

    try:
        server = SMS2DesktopHTTPServer(
            (resolved_host, configured_port),
            request_queue,
        )
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            LOGGER.error(
                "port already in use: %s:%d; change port in config.json and restart",
                resolved_host,
                configured_port,
            )
        else:
            LOGGER.error(
                "could not listen on %s:%d: %s",
                resolved_host,
                configured_port,
                exc,
            )
        manager.close()
        return 4

    server_thread = threading.Thread(
        target=server.serve_forever,
        name="sms2desktop-http-server",
        daemon=True,
    )
    server_thread.start()
    LOGGER.info("listening on %s:%d", resolved_host, configured_port)
    LOGGER.info("webhook endpoint: http://%s:%d/webhook", resolved_host, configured_port)
    if sys.platform == "win32" and args.foreground:
        LOGGER.info("服务正在运行在 %s:%d 中", resolved_host, configured_port)
    install_signal_handlers(manager)

    try:
        manager.run()
    except KeyboardInterrupt:
        manager.close()
    finally:
        LOGGER.info("stopping %s", APP_NAME)
        server.shutdown()
        server.server_close()
        try:
            manager.root.destroy()
        except tk.TclError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
