"""Exercise the downloader with generated manifests and no network or game files."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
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
