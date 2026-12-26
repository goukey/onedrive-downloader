import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import onedrive_downloader as od
import paths
import send_to_aria2 as aria2


class FakeResponse:
    def __init__(self, url="", json_data=None, status_code=200, text="", headers=None):
        self.url = url
        self._json_data = json_data
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text or (json.dumps(json_data) if json_data is not None else "")

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308) and "Location" in self.headers

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._json_data is None:
            raise ValueError("not json")
        return self._json_data


class TestOneDriveDownloader(unittest.TestCase):
    def test_auth_headers_no_accept_encoding(self):
        headers = od._build_auth_headers({"authScheme": "bearer", "token": "tok"})
        self.assertNotIn("Accept-Encoding", headers)
        self.assertEqual(headers["Authorization"], "Bearer tok")

    def test_resolve_redeem_stops_before_onedrive_live(self):
        session = mock.Mock()
        session.get.return_value = FakeResponse(
            status_code=301,
            headers={
                "Location": "https://onedrive.live.com/:f:/g/personal/ABC/xyz?migratedtospo=true&redeem=R123"
            },
        )
        redeem = od._resolve_redeem(session, "https://1drv.ms/f/c/abc")
        self.assertEqual(redeem, "R123")
        self.assertEqual(session.get.call_count, 1)
        self.assertFalse(session.get.call_args.kwargs.get("allow_redirects"))

    def test_single_file_share_link(self):
        session = mock.Mock()
        session.post.return_value = FakeResponse(
            json_data={"authScheme": "badger", "token": "T1"}
        )

        def fake_get(url, headers=None, timeout=None, allow_redirects=True):
            if "1drv.ms" in url:
                return FakeResponse(
                    status_code=301,
                    headers={"Location": "https://onedrive.live.com/:v:/g/personal/ABC/x?redeem=R1"},
                )
            if "/shares/u!R1/driveitem" in url:
                return FakeResponse(
                    json_data={
                        "name": "video.mp4",
                        "size": 1234,
                        "@microsoft.graph.downloadUrl": "https://dl/video.mp4",
                    }
                )
            raise AssertionError(f"unexpected GET: {url}")

        session.get.side_effect = fake_get
        files = od.getFiles("https://1drv.ms/v/s!abc", req=session)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["name"], "video.mp4")
        self.assertEqual(files[0]["rel_path"], "video.mp4")
        self.assertEqual(files[0]["raw_url"], "https://dl/video.mp4")

    def test_recursion_pagination_and_rel_path(self):
        session = mock.Mock()
        session.post.return_value = FakeResponse(
            json_data={"authScheme": "badger", "token": "T1"}
        )
        get_calls = []

        def fake_get(url, headers=None, timeout=None, allow_redirects=True):
            get_calls.append((url, timeout))
            if "1drv.ms" in url:
                return FakeResponse(
                    status_code=301,
                    headers={"Location": "https://onedrive.live.com/:f:/g/personal/ABC/x?redeem=R1"},
                )
            if "/shares/u!R1/driveitem" in url:
                return FakeResponse(
                    json_data={
                        "id": "ABC!1",
                        "parentReference": {"driveId": "ABC"},
                        "folder": {},
                    }
                )
            if "page=2" in url:
                return FakeResponse(
                    json_data={
                        "value": [
                            {"name": "dup.zip", "size": 2, "@microsoft.graph.downloadUrl": "https://dl/2"}
                        ]
                    }
                )
            if "SUB!99" in url:
                return FakeResponse(
                    json_data={
                        "value": [
                            {"name": "dup.zip", "size": 3, "@content.downloadUrl": "https://dl/3"}
                        ]
                    }
                )
            self.assertNotIn("orderby=", url)
            return FakeResponse(
                json_data={
                    "value": [
                        {"name": "sub", "id": "SUB!99", "folder": {}},
                    ],
                    "@odata.nextLink": "https://my.microsoftpersonalcontent.com/next?page=2",
                }
            )

        session.get.side_effect = fake_get
        files = od.getFiles("https://1drv.ms/f/s!abc", req=session)
        self.assertEqual([f["rel_path"] for f in files], ["sub/dup.zip", "dup.zip"])
        self.assertEqual(session.post.call_count, 1)
        self.assertEqual(len([u for u, _ in get_calls if "/shares/" in u]), 1)
        self.assertTrue(all(t == od.REQUEST_TIMEOUT for _, t in get_calls))

    def test_cache_cleared_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            tmp_json = cache_dir / "tmp.json"
            tmp_json.write_text('[{"name":"stale"}]', encoding="utf-8")
            with mock.patch.object(od, "CACHE_DIR", cache_dir), mock.patch.object(
                od, "TEMP_JSON_PATH", tmp_json
            ), mock.patch.object(od, "getFiles", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    od.get_onedrive_files_list("https://1drv.ms/bad")
            self.assertEqual(json.loads(tmp_json.read_text(encoding="utf-8")), [])


class TestSendToAria2(unittest.TestCase):
    def test_load_save_config_and_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            cfg = cache_dir / "aria2_config.json"
            bak = cache_dir / "aria2_config.json.bak"
            bak.write_text("old", encoding="utf-8")
            cfg.write_text("{corrupt", encoding="utf-8")
            with mock.patch.object(aria2, "CACHE_DIR", cache_dir), mock.patch.object(
                aria2, "CONFIG_FILE", cfg
            ):
                self.assertIsNone(aria2.load_config())
                aria2.save_config({"rpc": "http://127.0.0.1:6800/jsonrpc", "secret": "s"})
                self.assertEqual(aria2.load_config()["secret"], "s")
                if os.name == "posix":
                    self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o600)

    def test_parse_downloads_prefers_rel_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_json = Path(tmp) / "tmp.json"
            tmp_json.write_text(
                json.dumps([
                    {
                        "name": "dup.zip",
                        "rel_path": "dirA/dup.zip",
                        "raw_url": "https://dl/a",
                        "size": 10,
                    },
                    {
                        "name": "b.zip",
                        "raw_url": "https://dl/b",
                        "size": 20,
                    },
                ]),
                encoding="utf-8",
            )
            with mock.patch.object(aria2, "TEMP_JSON_PATH", tmp_json):
                downloads = aria2.parse_downloads()
            self.assertEqual([(d[0], d[1]) for d in downloads], [(1, "dirA/dup.zip"), (2, "b.zip")])

    def test_select_files_validation(self):
        downloads = [(1, "a", "u1", 1), (2, "b", "u2", 2)]
        with mock.patch("builtins.input", side_effect=["", "0", "2-1", "1-2"]):
            selected = aria2.select_files(downloads)
        self.assertEqual([s[1] for s in selected], ["a", "b"])

    def test_export_does_not_prompt_aria2_config(self):
        with mock.patch.object(
            aria2, "parse_downloads", return_value=[(1, "a.txt", "https://dl/a", 1024)]
        ), mock.patch.object(aria2, "get_aria2_config") as mock_cfg, mock.patch(
            "builtins.input", side_effect=["2", "y", ""]
        ), tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                aria2.main()
            finally:
                os.chdir(old_cwd)
        mock_cfg.assert_not_called()

    def test_send_to_aria2_single_post_and_timeout(self):
        cfg = {"rpc": "http://127.0.0.1:6800/jsonrpc", "secret": "s"}
        with mock.patch.object(
            aria2.requests, "post", return_value=FakeResponse(json_data={"result": "gid1"})
        ) as mp:
            res = aria2.send_to_aria2("a.txt", "https://dl/a", cfg)
        self.assertEqual(res["result"], "gid1")
        self.assertEqual(mp.call_count, 1)
        self.assertEqual(mp.call_args.kwargs.get("timeout"), 10)


class TestGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import gui
        from PyQt6.QtWidgets import QApplication
        cls.gui = gui
        cls.app = QApplication.instance() or QApplication([])

    def test_stdout_none_and_auto_load_config(self):
        orig_out, orig_err = sys.stdout, sys.stderr
        try:
            sys.stdout = None
            sys.stderr = None
            with mock.patch.object(
                self.gui,
                "load_config",
                return_value={"rpc": "http://127.0.0.1:6800/jsonrpc", "secret": "pw"},
            ):
                win = self.gui.MainWindow()
                try:
                    self.assertEqual(win.rpc_input.text(), "http://127.0.0.1:6800/jsonrpc")
                    self.assertEqual(win.secret_input.text(), "pw")
                    self.assertTrue(hasattr(sys.stdout, "_lock"))
                finally:
                    win.close()
        finally:
            sys.stdout, sys.stderr = orig_out, orig_err

    def test_validate_link_rejects_bare_prefix(self):
        with mock.patch.object(self.gui, "load_config", return_value=None):
            win = self.gui.MainWindow()
            try:
                win.validate_link("https://1drv.ms/")
                self.assertFalse(win.get_files_btn.isEnabled())
                win.validate_link("https://1drv.ms/f/s!abc")
                self.assertTrue(win.get_files_btn.isEnabled())
            finally:
                win.close()

    def test_partial_push_keeps_failed_rows_checked(self):
        with mock.patch.object(self.gui, "load_config", return_value=None):
            win = self.gui.MainWindow()
            try:
                win._on_fetch_finished([
                    {"name": "a.txt", "rel_path": "a.txt", "size": 100, "raw_url": "https://dl/a"},
                    {"name": "b.txt", "rel_path": "b.txt", "size": 200, "raw_url": "https://dl/b"},
                ])
                win.file_table.cellWidget(0, 0).setChecked(True)
                win.file_table.cellWidget(1, 0).setChecked(True)
                win._pending_config = {"rpc": "http://127.0.0.1:6800/jsonrpc", "secret": ""}
                win._last_succeeded_rows = set()
                win._on_push_item_result(0, True, "gid-1")
                win._on_push_item_result(1, False, "invalid URI")
                with mock.patch.object(self.gui, "QMessageBox"):
                    win._on_push_finished(1, 1, "")
                self.assertFalse(win.file_table.cellWidget(0, 0).isChecked())
                self.assertTrue(win.file_table.cellWidget(1, 0).isChecked())
            finally:
                win.close()

    def test_close_event_requests_interruption(self):
        with mock.patch.object(self.gui, "load_config", return_value=None):
            win = self.gui.MainWindow()
            fake_worker = mock.Mock()
            fake_worker.isRunning.return_value = True
            win._push_worker = fake_worker
            win.close()
            fake_worker.requestInterruption.assert_called_once()
            fake_worker.wait.assert_called_once_with(5000)

    def test_icon_theme_switching_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "ui_config.json"
            with mock.patch.object(self.gui, "CACHE_DIR", Path(tmp)), mock.patch.object(
                self.gui, "UI_CONFIG_FILE", cfg
            ), mock.patch.object(self.gui, "load_config", return_value=None):
                win = self.gui.MainWindow()
                try:
                    self.assertIsNotNone(self.gui._get_app_icon("dark"))
                    self.assertIsNotNone(self.gui._get_app_icon("light"))
                    idx_light = win.icon_theme_combo.findData("light")
                    win.icon_theme_combo.setCurrentIndex(idx_light)
                    saved = json.loads(cfg.read_text(encoding="utf-8"))
                    self.assertEqual(saved["icon_theme"], "light")
                finally:
                    win.close()


if __name__ == "__main__":
    unittest.main()
