import http.client
import json
import queue
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import sms2desktop


PROJECT_ROOT = Path(__file__).resolve().parent


class MacAppBundleTests(unittest.TestCase):
    def test_runtime_resources_are_bundled_and_current(self) -> None:
        resources = PROJECT_ROOT / "SMS2Desktop.app" / "Contents" / "Resources"
        for filename in ("sms2desktop.py", "config.json"):
            source = PROJECT_ROOT / filename
            bundled = resources / filename
            self.assertTrue(bundled.is_file(), f"missing app resource: {bundled}")
            self.assertEqual(
                bundled.read_bytes(),
                source.read_bytes(),
                f"stale app resource: {bundled}; run ./build_app.command",
            )


class ConfigTests(unittest.TestCase):
    def test_loads_default_shape(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"host": "192.168.1.25", "port": 8899}', encoding="utf-8")
            config = sms2desktop.load_config(path)
        self.assertEqual(config.host, "192.168.1.25")
        self.assertEqual(config.port, 8899)

    def test_rejects_unspecified_host(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"host": "0.0.0.0", "port": 8787}', encoding="utf-8")
            with self.assertRaises(sms2desktop.ConfigurationError):
                sms2desktop.load_config(path)

    def test_rejects_invalid_port(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"host": "auto", "port": 70000}', encoding="utf-8")
            with self.assertRaises(sms2desktop.ConfigurationError):
                sms2desktop.load_config(path)

    def test_windows_log_path_is_local_app_data_style(self) -> None:
        path = sms2desktop.default_log_path("win32")
        self.assertEqual(path.name, "SMS2Desktop.log")
        self.assertEqual(path.parent.name, "SMS2Desktop")


class PayloadTests(unittest.TestCase):
    def test_form_payload_preserves_unicode(self) -> None:
        mapping = sms2desktop.mapping_from_body(
            "application/x-www-form-urlencoded; charset=utf-8",
            "from=10086&content=%E6%B5%8B%E8%AF%95%20%F0%9F%93%A9".encode(),
        )
        message = sms2desktop.message_from_mapping(mapping)
        self.assertEqual(message.sender, "10086")
        self.assertEqual(message.content, "测试 📩")

    def test_json_payload_supports_optional_fields(self) -> None:
        body = json.dumps(
            {
                "from": "1069",
                "content": "验证码 123456",
                "receive_time": "2026-08-19 22:00:00",
                "device_mark": "备用机",
                "card_slot": "SIM1",
            },
            ensure_ascii=False,
        ).encode("utf-8")
        mapping = sms2desktop.mapping_from_body("application/json", body)
        message = sms2desktop.message_from_mapping(mapping)
        self.assertEqual(message.received_at, "2026-08-19 22:00:00")
        self.assertEqual(message.device_mark, "备用机")

    def test_missing_content_is_rejected(self) -> None:
        with self.assertRaises(sms2desktop.PayloadError):
            sms2desktop.message_from_mapping({"from": "10086"})


class VerificationCodeTests(unittest.TestCase):
    def test_extracts_numeric_code_after_keyword(self) -> None:
        self.assertEqual(
            sms2desktop.extract_verification_code("您的验证码是：123456，请勿泄露"),
            "123456",
        )

    def test_extracts_alphanumeric_code_before_keyword(self) -> None:
        self.assertEqual(
            sms2desktop.extract_verification_code("ABC12 是您的验证码"),
            "ABC12",
        )

    def test_extracts_english_keyword_code(self) -> None:
        self.assertEqual(
            sms2desktop.extract_verification_code("Your Code: a1B2c"),
            "a1B2c",
        )

    def test_rejects_reply_messages(self) -> None:
        self.assertIsNone(
            sms2desktop.extract_verification_code("回复验证码：123456")
        )

    def test_rejects_invalid_code_length(self) -> None:
        self.assertIsNone(
            sms2desktop.extract_verification_code("验证码：1234567")
        )

    def test_ignores_smsforwarder_subid_metadata(self) -> None:
        self.assertIsNone(
            sms2desktop.extract_verification_code("验证码测试成功\nSubId: 0")
        )

    def test_does_not_copy_unrelated_numbers(self) -> None:
        self.assertIsNone(
            sms2desktop.extract_verification_code("订单号 123456，欢迎使用")
        )


class HTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.messages: queue.Queue[sms2desktop.SMSMessage] = queue.Queue()
        self.server = sms2desktop.SMS2DesktopHTTPServer(("127.0.0.1", 0), self.messages)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method: str, path: str, body: bytes = b"", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        payload = response.read()
        connection.close()
        return response.status, json.loads(payload.decode("utf-8"))

    def test_health_endpoint(self) -> None:
        status, payload = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"ok": True})

    def test_post_form_enqueues_message(self) -> None:
        status, payload = self.request(
            "POST",
            "/webhook",
            body=b"from=10086&content=hello",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Content-Length": "24",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        message = self.messages.get(timeout=1)
        self.assertEqual(message.sender, "10086")
        self.assertEqual(message.content, "hello")

    def test_get_webhook_enqueues_message(self) -> None:
        status, payload = self.request(
            "GET",
            "/webhook?from=10010&content=hello%20get",
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(self.messages.get(timeout=1).content, "hello get")

    def test_duplicate_payload_is_acknowledged_without_second_message(self) -> None:
        body = b"from=10086&content=same&receive_time=2026-08-19"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Content-Length": str(len(body)),
        }
        first_status, first_payload = self.request("POST", "/webhook", body, headers)
        second_status, second_payload = self.request("POST", "/webhook", body, headers)
        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertFalse(first_payload.get("duplicate", False))
        self.assertTrue(second_payload["duplicate"])
        self.messages.get(timeout=1)
        with self.assertRaises(queue.Empty):
            self.messages.get(timeout=0.1)

    def test_unknown_route_is_rejected(self) -> None:
        status, payload = self.request("GET", "/")
        self.assertEqual(status, 404)
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
