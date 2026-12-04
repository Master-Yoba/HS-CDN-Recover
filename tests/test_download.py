"""Exercise the downloader with generated manifests and no network or game files."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import os
import tempfile
from contextlib import ExitStack
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import download_hearthstone as downloader


class ClientDownloaderTests(unittest.TestCase):
    def test_select_one_or_more_languages(self):
        offered = ["enUS", "frFR", "ruRU"]
        self.assertEqual(downloader.choose(offered, "2,ruRU,frfr"), offered)
        self.assertEqual(downloader.choose(offered, "all"), offered)
        with self.assertRaises(ValueError):
            downloader.choose(offered, "deDE")
        with patch("builtins.input", side_effect=["", "3"]):
            self.assertEqual(downloader.choose(offered, None), ["enUS", "ruRU"])

    def test_manifest_includes_shared_files_once_and_only_selected_locales(self):
        names = ["Hearthstone.exe", "Data/Win/dbf.unity3d", "Strings/enUS/GLOBAL.txt",
                 "Strings/frFR/GLOBAL.txt", "Strings/ruRU/GLOBAL.txt", "other-platform"]
        tags = {"Windows": 0xf8, "US": 0xfc, "enUS": 0xe4, "frFR": 0xd4, "ruRU": 0xcc}
        manifest = b"IN\x01\x10" + struct.pack(">HI", len(tags), len(names))
        for name, mask in tags.items():
            manifest += name.encode() + b"\0\0\1" + bytes([mask])
        for i, name in enumerate(names):
            manifest += name.encode() + b"\0" + bytes([i])*16 + struct.pack(">I", 12)
        paths, languages = downloader.install(manifest, lambda offered: downloader.choose(offered, "frFR"))
        self.assertEqual(list(paths), names[:4])
        self.assertEqual(languages, ["enUS", "frFR"])

    def test_mac_install_resume_and_platform_isolation(self):
        app = "Hearthstone.app/Contents/MacOS/Hearthstone"
        assets = {"Hearthstone.exe": b"windows", app: bytes.fromhex("cffaedfe"),
                  "Hearthstone.app/Contents/Info.plist": b"plist", "Data/OSX/dbf.unity3d": b"cards",
                  "Strings/enUS/GLOBAL.txt": b"text"}
        tags = {"Windows": 0x80, "OSX": 0x78, "US": 0xf8, "enUS": 0xf8}
        manifest = b"IN\x01\x10" + struct.pack(">HI", len(tags), len(assets))
        for tag, mask in tags.items():
            manifest += tag.encode() + b"\0\0\1" + bytes([mask])
        encoded = {}
        blobs = {}
        for name, body in assets.items():
            digest = hashlib.md5(body).digest()
            blob = b"BLTE" + bytes(4) + b"N" + body
            key = hashlib.md5(blob).hexdigest()
            encoded[digest.hex()] = key
            blobs[key] = blob
            manifest += name.encode() + b"\0" + digest + struct.pack(">I", len(body))
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            stack.enter_context(patch.object(sys, "argv", ["download_hearthstone.py", folder, "--languages", "enUS"]))
            stack.enter_context(patch.object(sys, "platform", "darwin"))
            stack.enter_context(patch.object(downloader, "config", return_value={"install": "i", "encoding": "e"}))
            stack.enter_context(patch.object(downloader, "metadata", return_value=manifest))
            stack.enter_context(patch.object(downloader, "encoding", return_value=encoded))
            stack.enter_context(patch.object(downloader, "make_routes", return_value={}))
            fetch = stack.enter_context(patch.object(downloader, "fetch", side_effect=lambda kind, key: blobs[key]))
            downloader.main()
            self.assertEqual((root / app).read_bytes(), assets[app])
            self.assertFalse((root / "Hearthstone.exe").exists())
            if os.name == "posix":
                self.assertTrue(os.access(root / app, os.X_OK))
                self.assertFalse(os.access(root / "Strings/enUS/GLOBAL.txt", os.X_OK))
                (root / app).chmod(0o600)
            fetch.reset_mock()
            downloader.main()
            fetch.assert_not_called()
            if os.name == "posix":
                self.assertTrue(os.access(root / app, os.X_OK))
            marker = root / ".solostone-download"
            marker.write_text(downloader.BUILD)  # Existing Windows download
            with self.assertRaisesRegex(ValueError, "empty output folder"):
                downloader.main()

    def test_file_can_move_from_an_archive_to_a_loose_object(self):
        paths = {"base": ("hash1", 6), "language": ("hash2", 7)}
        keys = {"hash1": "key1", "hash2": "key2"}
        index = {"key1": ("archive", (20, 15))}
        def fetch(kind, key, span, required_end=0):
            if key == "archive":
                raise downloader.Missing("removed")
            return b"BLTE"
        with ThreadPoolExecutor(2) as pool, patch.object(downloader, "config", return_value={"archives": "archive"}), \
                patch.object(downloader, "archive_index", return_value=index), patch.object(downloader, "fetch", side_effect=fetch):
            self.assertEqual(downloader.make_routes(pool, keys, paths, "cdn", False), {})

    def test_missing_language_object_fails_check(self):
        with ThreadPoolExecutor(1) as pool, patch.object(downloader, "config", return_value={"archives": ""}), \
                patch.object(downloader, "fetch", side_effect=downloader.Missing("404")):
            with self.assertRaisesRegex(downloader.Missing, "Strings/frFR"):
                downloader.make_routes(pool, {"hash": "encoded"}, {"Strings/frFR/GLOBAL.txt": ("hash", 4)}, "cdn", False)

    def test_pinned_build_can_be_resolved_without_catalog(self):
        with patch.object(downloader, "catalog", side_effect=AssertionError):
            self.assertEqual(downloader.resolve(downloader.PIN), (downloader.BUILD, downloader.CDN))
