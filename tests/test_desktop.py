"""Offline launcher checks with synthetic catalog, manifest and transfer data."""
from contextlib import ExitStack
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import patch
import hashlib
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import desktop_launcher as desktop
except ModuleNotFoundError as exc:
    if sys.platform == "win32" or exc.name not in ("tkinter", "_tkinter"):
        raise
    raise unittest.SkipTest("Tkinter is not installed") from exc

cdn = desktop.cdn


class WorkerTests(unittest.TestCase):
    def job(self, *, check=False, folder="", reuse="", stop=None):
        events = []
        desktop.run_job(cdn.PIN, ["frFR", "ruRU"], folder, reuse, check,
                        stop or Event(), lambda *event: events.append(event))
        return events

    def test_catalog_uses_exact_us_records_and_deduplicates(self):
        rows = [{"seqn": i} for i in range(4)]
        versions = ["37.1.0.1", "37.1.0.1", "bad", "37.1.0.2.1"]
        history = {"results": rows, "per_page": 4, "total": 5}
        with patch.object(cdn, "catalog", return_value=history) as catalog, \
                patch.object(cdn, "us_record", side_effect=lambda i: {"version_name": versions[i]}):
            self.assertEqual(desktop.catalog_page(1), (["37.1.0.1", "37.1.0.2.1"], True))
            catalog.assert_called_once_with("seqn", file="versions", page=1)

    def test_check_and_download_use_exact_selection(self):
        with patch.object(cdn, "main") as main:
            self.assertEqual(self.job(check=True)[-1], ("finished", "available"))
            self.assertEqual(main.call_args.args[0], ["--platform", "windows", "--version", cdn.PIN,
                                                      "--languages", "frFR,ruRU", "--check"])
            self.assertEqual(self.job(folder="new folder", reuse="existing")[-1], ("finished", "done", "new folder"))
            self.assertEqual(main.call_args.args[0][-4:], ["--reuse", "existing", "--", "new folder"])

    def test_preflight_errors_and_details(self):
        for exc, status in [(cdn.Missing("404"), "missing"), (cdn.LookupFailure("offline"), "indeterminate"),
                            (ValueError("bad index"), "indeterminate"), (cdn.LanguageError("locale"), "unsupported"),
                            (cdn.SpaceError("space"), "space"), (cdn.OutputFolderError("occupied"), "bad_folder")]:
            with self.subTest(status=status), patch.object(cdn, "main", side_effect=exc):
                events = self.job(check=True)
                self.assertEqual(events[-1], ("finished", status))
                self.assertIn(str(exc), events[-2][1])

    def test_cancel_during_transfer_then_resume_and_repair(self):
        body = b"synthetic content"
        blob = b"BLTE" + bytes(4) + b"N" + body
        content_key = hashlib.md5(body).hexdigest()
        encoded = hashlib.md5(blob).hexdigest()
        stop = Event()
        with tempfile.TemporaryDirectory() as folder, ExitStack() as mocks:
            root = Path(folder)
            mocks.enter_context(patch.object(cdn, "config", return_value={"install": "i", "encoding": "e"}))
            mocks.enter_context(patch.object(cdn, "metadata", return_value=b"metadata"))
            mocks.enter_context(patch.object(cdn, "install", return_value=({"sample": (content_key, len(body))}, ["enUS", "frFR", "ruRU"])))
            mocks.enter_context(patch.object(cdn, "encoding", return_value={content_key: encoded}))
            mocks.enter_context(patch.object(cdn, "make_routes", return_value={}))

            def interrupt_fetch(*_):
                stop.set()
                return blob
            with patch.object(cdn, "fetch", side_effect=interrupt_fetch):
                self.assertEqual(self.job(folder=folder, stop=stop)[-1], ("finished", "cancelled"))
            self.assertEqual([p.name for p in root.iterdir()], [".solostone-download"])
            with patch.object(cdn, "fetch", return_value=b"corrupt"):
                self.assertEqual(self.job(folder=folder)[-1], ("finished", "failed"))
                self.assertFalse((root / "sample").exists())
            with patch.object(cdn, "fetch", return_value=blob) as fetch:
                events = self.job(folder=folder)
                self.assertIn(("stage", "transfer", 1, 1), events)
                self.assertEqual(events[-1], ("finished", "done", folder))
                self.assertEqual((root / "sample").read_bytes(), body)
                self.job(folder=folder)
                fetch.assert_called_once()


class LauncherTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = desktop.tk.Tk()
        except desktop.tk.TclError:
            if sys.platform == "win32":
                raise
            self.skipTest("A Tk display is required")
        self.root.withdraw()
        self.app = desktop.Launcher(self.root, load_catalog=False)
        self.addCleanup(self.app.close)

    def until(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, "Timed out waiting for Tk worker")
            self.root.update()
            time.sleep(.005)

    def test_default_fallback_catalog_retry_and_unchecked_selection(self):
        app = self.app
        self.assertEqual((app.version.get(), app.language.get()), (cdn.PIN, "English"))
        self.assertEqual([code for code, val in app.locales.items() if val.get()], ["enUS"])
        candidate = "37.1.0.1"
        ui_thread = get_ident()
        threads = []

        def offline(page):
            threads.append(get_ident())
            raise cdn.LookupFailure("offline")
        with patch.object(desktop, "catalog_page", side_effect=offline):
            app.load_page()
            self.until(lambda: app.catalog_status == "catalog_error")
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], ui_thread)
        self.assertEqual(tuple(app.versions.cget("values")), (cdn.PIN,))
        self.assertEqual(app.version.get(), cdn.PIN)
        with patch.object(desktop, "catalog_page", return_value=([candidate, cdn.PIN], False)) as catalog:
            app.load_page()
            self.until(lambda: app.catalog_status == "candidates")
            catalog.assert_called_once_with(1)
        self.assertEqual(tuple(app.versions.cget("values")), (cdn.PIN, candidate))
        app.version.set(candidate)
        self.assertEqual(app.status, ("unchecked",))
        with patch.object(cdn, "main"):
            app.start(True)
            self.until(lambda: app.stop is None)
        self.assertEqual(app.status, ("available",))
        app.locales["frFR"].set(True)
        self.assertEqual(app.status, ("unchecked",))

    def test_localization_and_multiselect_are_independent(self):
        app = self.app
        self.assertEqual(set(desktop.GAME_NAMES), set(cdn.LANGUAGES))
        app.locales["enUS"].set(False)
        app.start(True)
        self.assertEqual(app.status, ("no_locales",))
        for language in desktop.UI_LANGUAGES:
            app.language.set(language)
            app.translate()
            self.assertEqual(app.status_label.cget("text"), app.tr("no_locales"))
            self.assertEqual(self.root.title(), app.tr("title"))
        app.locales["frFR"].set(True)
        app.locales["ruRU"].set(True)
        app.start(False)
        self.assertEqual(app.status, ("no_output",))
        with patch.object(cdn, "main") as main:
            app.start(True)
            self.until(lambda: app.stop is None)
            self.assertIn("frFR,ruRU", main.call_args.args[0])
        self.assertEqual(app.status_label.cget("text"), desktop.TEXT["available"][2])

    def test_cancellation_wins_over_queued_success(self):
        app = self.app
        with patch.object(cdn, "main"):
            app.start(True)
            app.cancel_job()
            self.until(lambda: app.stop is None)
        self.assertEqual(app.status, ("cancelled",))
        self.assertFalse(app.versions.instate(["disabled"]))
