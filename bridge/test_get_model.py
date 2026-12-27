"""Tests for the model downloader and the STT check's scoring (offline).

Run:  python3 test_get_model.py            (from bridge/)
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from get_model import MODELS, Model, fetch, model_path
from stt_check import word_errors, words


class FetchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.payload = b"model bytes " * 1000
        self.source = self.dir / "source.bin"
        self.source.write_bytes(self.payload)
        self.dest = self.dir / "models"

    def model(self, sha256: str) -> Model:
        return Model("m.gguf", self.source.as_uri(), sha256, len(self.payload))

    def test_a_connection_that_ends_early_is_not_called_a_bad_file(self):
        whole = self.model(hashlib.sha256(self.payload).hexdigest())
        with self.assertRaisesRegex(ConnectionError, "12000 of 12010"):
            fetch(whole._replace(size=whole.size + 10), self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_the_system_checks_the_certificate(self):
        # Python on Windows knows only the roots Windows has already needed; Windows can fetch the others.
        context, used = object(), []
        store = SimpleNamespace(SSLContext=lambda protocol: context)
        real = urllib.request.urlopen

        def urlopen(url, **options):
            used.append(options.pop("context"))
            return real(url, **options)

        with mock.patch.dict(sys.modules, truststore=store), mock.patch("urllib.request.urlopen", urlopen):
            fetch(self.model(hashlib.sha256(self.payload).hexdigest()), self.dest)
        self.assertEqual(used, [context])

    def test_downloads_and_verifies(self):
        path = fetch(self.model(hashlib.sha256(self.payload).hexdigest()), self.dest)
        self.assertEqual(path.read_bytes(), self.payload)
        self.assertEqual([p.name for p in self.dest.iterdir()], ["m.gguf"])

    def test_wrong_checksum_is_refused_and_leaves_nothing(self):
        with self.assertRaises(ValueError):
            fetch(self.model("0" * 64), self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_existing_good_file_is_not_downloaded_again(self):
        model = self.model(hashlib.sha256(self.payload).hexdigest())
        fetch(model, self.dest)
        self.source.unlink()                       # a second download would now fail
        self.assertTrue(fetch(model, self.dest).exists())

    def test_registry_is_pinned(self):
        for files in MODELS.values():
            for model in files:
                self.assertRegex(model.sha256, r"^[0-9a-f]{64}$")
                self.assertRegex(model.url, r"^https://huggingface\.co/.+/resolve/[0-9a-f]{40}/")
                self.assertNotIn("/", model.filename)

    def test_voice_comes_with_its_settings_file(self):
        # Piper looks for them next to the voice, under this exact name.
        voice = model_path("mihai")
        self.assertEqual([m.filename for m in MODELS["mihai"]], [voice.name, voice.name + ".json"])


class ScoringTests(unittest.TestCase):
    def test_punctuation_and_case_do_not_count(self):
        self.assertEqual(word_errors("Cât e ceasul?", "cât e ceasul"), 0)

    def test_old_cedilla_letters_match_comma_letters(self):
        self.assertEqual(words("şi ţară"), words("și țară"))

    def test_substitution_insertion_deletion(self):
        self.assertEqual(word_errors("aprinde lumina", "stinge lumina"), 1)
        self.assertEqual(word_errors("aprinde lumina", "aprinde lumina acum"), 1)
        self.assertEqual(word_errors("aprinde lumina acum", "aprinde lumina"), 1)

    def test_missing_diacritics_do_count(self):
        self.assertEqual(word_errors("fă cafea", "fa cafea"), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
