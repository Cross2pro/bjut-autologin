#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核心逻辑单元测试（离线可运行，不依赖校园网环境）。"""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import accounts
import bjut
import bjut_auto_login_with_config
import bjut_watch
from bjut_auto_login import BJUTAutoLogin
import config
import quota
import requests


class TestBJUTAutoLogin(unittest.TestCase):
    def test_enc_pwd_and_normalize(self):
        client = BJUTAutoLogin("S202500001", "Abc123", network_type="wifi")
        self.assertEqual(client.network_type, "wireless")
        self.assertEqual(client.normalize_network_type("Ethernet"), "wired")
        self.assertEqual(client.normalize_network_type("WLAN"), "wireless")
        self.assertEqual(client.enc_pwd(""), "")
        self.assertEqual(client.enc_pwd("x" * 513), "-1")
        # '0' (0x30) ^ 22 (0x16) = 0x26
        self.assertEqual(client.enc_pwd("0", key=22), "26")

    def test_build_login_request_wired_and_wireless(self):
        client = BJUTAutoLogin("S202500001", "secret@1", network_type="wired")
        url_w, params_w, headers_w = client.build_login_request("10.19.1.2", "wired")
        self.assertIn(":801/eportal/portal/login", url_w)
        self.assertEqual(headers_w["Host"], "lgn.bjut.edu.cn:801")
        self.assertTrue(dict(params_w)["wlan_user_mac"])

        url_wl, params_wl, headers_wl = client.build_login_request(None, "wireless")
        self.assertEqual(url_wl, "https://wlgn.bjut.edu.cn/drcom/login")
        self.assertEqual(headers_wl["Host"], "wlgn.bjut.edu.cn")
        self.assertEqual(headers_wl["Referer"], "https://wlgn.bjut.edu.cn/")
        p_dict = dict(params_wl)
        self.assertEqual(p_dict["callback"], "dr1003")
        self.assertEqual(p_dict["DDDDD"], "S202500001")
        self.assertEqual(p_dict["upass"], "secret@1")
        self.assertEqual(p_dict["0MKKey"], "123456")
        self.assertEqual(p_dict["terminal_type"], "1")
        self.assertEqual(p_dict["jsVersion"], "4.1")
        langs = [v for k, v in params_wl if k == "lang"]
        self.assertEqual(langs, ["zh-cn", "zh"])
        # Ensure password redaction masks upass in error logs
        redacted = client._redact_sensitive("url: /drcom/login?DDDDD=S202500001&upass=secret%401&0MKKey=123456")
        self.assertNotIn("secret", redacted)
        self.assertIn("upass=******", redacted)

    def test_classify_hardware_port(self):
        classify = BJUTAutoLogin._classify_hardware_port
        self.assertEqual(classify("Wi-Fi"), "wireless")
        self.assertEqual(classify("Native 802.11 Intel(R) Wi-Fi 6 AX201"), "wireless")
        self.assertEqual(classify("无线局域网适配器 WLAN"), "wireless")
        self.assertEqual(classify("802.3 Realtek PCIe GbE Family Controller"), "wired")
        self.assertEqual(classify("以太网适配器 以太网"), "wired")
        self.assertIsNone(classify("vEthernet (WSL)"))
        self.assertIsNone(classify("WireGuard Tunnel"))
        self.assertIsNone(classify("Wintun Userspace Tunnel"))
        self.assertIsNone(classify("tun0"))
        self.assertIsNone(classify("Thunderbolt Bridge"))
        self.assertEqual(classify("Realtek Fortune Ethernet"), "wired")

    def test_windows_ipconfig_fallback_ip_boundary(self):
        client = BJUTAutoLogin("S202500001", "secret", network_type="auto", fallback_network_type="wired")
        fake_ipconfig = (
            "以太网适配器 以太网:\r\n"
            "   IPv4 地址 . . . . . . . . . . . . : 10.19.5.25\r\n"
            "无线局域网适配器 WLAN:\r\n"
            "   IPv4 地址 . . . . . . . . . . . . : 10.19.5.2\r\n"
        ).encode("gbk")
        with mock.patch("subprocess.check_output", side_effect=[OSError("no pwsh"), fake_ipconfig]):
            kind, detail = client._windows_detect_network_type(v46ip="10.19.5.2")
        self.assertEqual(kind, "wireless")
        self.assertIn("WLAN", detail)

    def test_auto_login_force_and_fallback(self):
        client = BJUTAutoLogin("S202500001", "secret", network_type="auto", fallback_network_type="wired")
        with mock.patch.object(client, "check_network_status", return_value=True), \
             mock.patch.object(client, "login") as mock_login, \
             redirect_stdout(io.StringIO()):
            self.assertTrue(client.auto_login(force=False))
            mock_login.assert_not_called()

        with mock.patch.object(client, "check_network_status", return_value=True), \
             mock.patch.object(client, "login", return_value=True) as mock_login, \
             mock.patch("time.sleep"), \
             redirect_stdout(io.StringIO()):
            self.assertTrue(client.auto_login(force=True))
            mock_login.assert_called_once()

        # Wired connection error should auto-fallback to wireless
        with mock.patch.object(client, "detect_network_type", return_value=("wired", "mock")), \
             mock.patch.object(client, "_send_login_request", side_effect=[(False, True), (True, False)]) as mock_send, \
             redirect_stdout(io.StringIO()):
            self.assertTrue(client.login(v46ip="10.19.1.2"))
            self.assertEqual(mock_send.call_count, 2)
            self.assertEqual(client.network_type, "wireless")

    def test_check_campus_status_and_zero_traffic_probe(self):
        client = BJUTAutoLogin("S202500001", "secret", network_type="auto")

        # 1) Online via intranet chkstatus -> 0 external traffic
        resp_on = mock.Mock(status_code=200, text='dr1002({"result":1,"v46ip":"10.19.5.254"})')
        with mock.patch.object(client.session, "get", return_value=resp_on) as mock_get:
            self.assertEqual(client.check_campus_status(), ("online", "10.19.5.254", "wlgn.bjut.edu.cn"))
            self.assertTrue(client.check_network_status())
            for call in mock_get.call_args_list:
                self.assertIn("bjut.edu.cn/drcom/chkstatus", call.args[0])

        # 2) Offline via intranet chkstatus -> immediately False without external fallback
        resp_off = mock.Mock(status_code=200, text='dr1002({"result":0,"v46ip":"10.19.5.254"})')
        with mock.patch.object(client.session, "get", return_value=resp_off) as mock_get:
            self.assertEqual(client.check_campus_status(), ("offline", "10.19.5.254", "wlgn.bjut.edu.cn"))
            self.assertFalse(client.check_network_status())
            self.assertEqual(mock_get.call_count, 2)

        # 3) Unreachable intranet -> respects allow_external_fallback & uses 204 probe
        resp_204 = mock.Mock(status_code=204, text="")
        with mock.patch.object(
            client.session, "get",
            side_effect=[requests.ConnectionError("no wlgn"), requests.ConnectionError("no lgn")]
        ):
            self.assertFalse(client.check_network_status(allow_external_fallback=False))

        with mock.patch.object(
            client.session, "get",
            side_effect=[requests.ConnectionError("no wlgn"), requests.ConnectionError("no lgn"), resp_204]
        ) as mock_get:
            self.assertTrue(client.check_network_status(allow_external_fallback=True))
            self.assertIn("generate_204", mock_get.call_args_list[-1].args[0])


class TestCampusWatcher(unittest.TestCase):
    def test_watcher_zero_traffic_transitions_and_relogin(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log_file = os.path.join(tmpdir, "watch.log")
            logger = bjut_watch.RotatingLogger(log_path=log_file, quiet=True, max_bytes=120)
            probe = BJUTAutoLogin("", "", network_type="auto")
            watcher = bjut_watch.CampusWatcher(
                interval=20,
                unreachable_interval=60,
                logger=logger,
                probe_client=probe,
            )

            # Online twice -> logs only on first state transition
            with mock.patch.object(probe, "check_campus_status", return_value=("online", "10.19.5.254", "wlgn.bjut.edu.cn")):
                self.assertEqual(watcher.check_once("startup"), 20.0)
                with open(log_file, encoding="utf-8") as f:
                    first_lines = f.read().splitlines()
                self.assertEqual(watcher.check_once("heartbeat"), 20.0)
                with open(log_file, encoding="utf-8") as f:
                    second_lines = f.read().splitlines()
                self.assertEqual(len(first_lines), 1)
                self.assertEqual(len(second_lines), 1)

            # Unreachable -> backs off silently without attempting login
            with mock.patch.object(probe, "check_campus_status", return_value=("unreachable", None, None)), \
                 mock.patch.object(bjut_watch, "resolve_account") as mock_resolve:
                self.assertEqual(watcher.check_once("heartbeat"), 60.0)
                mock_resolve.assert_not_called()

            # Offline -> triggers login with v46ip and verifies online via chkstatus
            fake_login_client = mock.Mock()
            fake_login_client.network_type = "wireless"
            fake_login_client.login.return_value = True
            with mock.patch.object(
                probe, "check_campus_status",
                side_effect=[
                    ("offline", "10.19.5.254", "wlgn.bjut.edu.cn"),
                    ("online", "10.19.5.254", "wlgn.bjut.edu.cn"),
                ]
            ), \
                 mock.patch.object(bjut_watch, "resolve_account", return_value=("S202500001", "secret", "wireless", "主号")), \
                 mock.patch.object(watcher, "_build_login_client", return_value=fake_login_client), \
                 mock.patch("time.sleep"):
                self.assertEqual(watcher.check_once("network-event"), 20.0)
                fake_login_client.login.assert_called_once_with(v46ip="10.19.5.254")
                self.assertEqual(watcher.last_state, "online")
                self.assertEqual(watcher.fail_count, 0)

            # Offline + failed login -> exponential backoff (5s, 10s)
            fake_login_client.login.return_value = False
            with mock.patch.object(probe, "check_campus_status", return_value=("offline", "10.19.5.254", "wlgn.bjut.edu.cn")), \
                 mock.patch.object(bjut_watch, "resolve_account", return_value=("S202500001", "secret", "wireless", "")), \
                 mock.patch.object(watcher, "_build_login_client", return_value=fake_login_client):
                self.assertEqual(watcher.check_once("heartbeat"), 5.0)
                self.assertEqual(watcher.check_once("heartbeat"), 10.0)

            # Verify rotation created backup when exceeding 120 bytes
            self.assertTrue(os.path.exists(log_file + ".1"))


class TestAccountsAndCLI(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.orig_dir = accounts.CONFIG_DIR
        self.orig_file = accounts.ACCOUNTS_FILE
        accounts.CONFIG_DIR = self.tmpdir.name
        accounts.ACCOUNTS_FILE = os.path.join(self.tmpdir.name, "accounts.json")
        self._migrate_patcher = mock.patch.object(
            accounts, "_migrate_from_config", return_value={"default": None, "accounts": []}
        )
        self._migrate_patcher.start()

    def tearDown(self):
        self._migrate_patcher.stop()
        accounts.CONFIG_DIR = self.orig_dir
        accounts.ACCOUNTS_FILE = self.orig_file
        self.tmpdir.cleanup()

    def test_accounts_crud_and_null_default_safety(self):
        self.assertTrue(accounts.add("S202500001", "pw1", "wired", "主号"))
        self.assertFalse(accounts.add("s202500001", "pw2", "wireless", ""))
        acc = accounts.resolve("主号")
        self.assertIsNotNone(acc)
        self.assertEqual(acc["password"], "pw2")
        self.assertEqual(acc["network_type"], "wireless")

        # Explicitly set default to None and verify remove() & bjut info do not crash
        data = accounts.load()
        data["default"] = None
        accounts.save(data)

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = bjut.main(["info", "S202500001"])
        self.assertEqual(rc, 0)
        self.assertIn("默认: 否", buf.getvalue())

        self.assertTrue(accounts.remove("S202500001"))
        self.assertIsNone(accounts.default_account())

    def test_non_interactive_missing_account_exits_cleanly(self):
        with mock.patch.dict(os.environ, {"BJUT_USERNAME": "", "BJUT_PASSWORD": ""}, clear=False), \
             mock.patch.dict(config.BJUT_CONFIG, {"username": "", "password": ""}, clear=False), \
             redirect_stdout(io.StringIO()):
            rc = bjut_auto_login_with_config.main(["--non-interactive"])
        self.assertEqual(rc, 1)


class TestQuotaParsing(unittest.TestCase):
    def test_dashboard_and_protect_parsing(self):
        dash_html = """
        <dt>2048 <small class="unit">MB</small></dt><dd>已用流量</dd>
        <dt>10240 <small class="unit">MB</small></dt><dd>可用流量</dd>
        <dt>0</dt><dd>消费保护</dd>
        <dt>15.50</dt><dd>账户余额</dd>
        <script>
        (function (user) { window.user = user || {}; })({"userRealName":"张三","userGroup":{"flowRate":0.001,"flowStart":12288,"userGroupName":"本科生套餐","ipMaxCount":3}});
        </script>
        """
        vals = quota._parse_dashboard(dash_html)
        self.assertEqual(vals["used_mb"], 2048.0)
        self.assertEqual(vals["left_mb"], 10240.0)
        self.assertEqual(vals["balance_yuan"], 15.5)

        u = quota._parse_user_json(dash_html)
        self.assertEqual(u["userGroup"]["ipMaxCount"], 3)

        p_html_unlim = '本周期消费限额：<p class="form-control-static">999999</p>本周期累计消费：<p class="form-control-static">1.25</p>'
        lim, used = quota._parse_protect(p_html_unlim)
        self.assertIsNone(lim)
        self.assertEqual(used, 1.25)

        table = quota.render({
            "username": "S202500001",
            "alias": "主号",
            "name": "张三",
            "plan": "本科生套餐",
            "total_mb": 12288,
            "used_mb": 2048,
            "left_mb": 10240,
            "balance_yuan": 15.5,
            "protect_yuan": 0.0,
            "protect_limit": None,
            "cycle_used_yuan": 0.0,
            "rate_yuan_per_mb": 0.001,
            "over_spend_yuan": 15.5,
            "over_extra_mb": 15500.0,
            "real_mb": 25740.0,
            "used_ratio": 2048 / 12288,
            "online": [],
            "online_count": 0,
            "max_devices": 3,
        })
        self.assertIn("S202500001", table)
        self.assertIn("本科生套餐", table)


if __name__ == "__main__":
    unittest.main()
