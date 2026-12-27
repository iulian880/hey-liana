"""Tests for the pronunciation of foreign names (offline, no packages needed).

Run:  python3 test_pronounce.py            (from bridge/)
"""

from __future__ import annotations

import unittest

from pronounce import ACRONYMS, NAMES, SUFFIXES, pronounce

# Every sound the voice "Mihai" was trained on (phoneme_counts in its .onnx.json).
KNOWN = set("abdefhijklmnopstuvwz əɔɨɪʊɡŋʃʒɾrʲˈˌ")


class PronounceTests(unittest.TestCase):
    def test_romanian_text_is_left_alone(self):
        for text in ("Mâine vor fi trei grade. Ai o întrebare?", "ai plecat, ue!", "Sitele de făină", ""):
            self.assertEqual(pronounce(text), [text] if text else [])

    def test_a_foreign_name_is_spelled_in_sounds(self):
        self.assertEqual(pronounce("Deschid Spotify acum."), ["Deschid [[spˈotifaɪ]] acum."])
        self.assertEqual(pronounce("deschid spotify acum."), ["deschid [[spˈotifaɪ]] acum."])

    def test_longer_names_win(self):
        self.assertEqual(pronounce("Potrivit Digi24 azi"), ["Potrivit [[dˈidʒi dˈouˌəzetʃʲʃipˈatɾu]] azi"])
        self.assertEqual(pronounce("Google Chrome merge"), ["Google [[kɾˈom]] merge"])

    def test_romanian_endings_stay_on_the_word(self):
        self.assertEqual(pronounce("Deschid YouTube-ul și site-urile"), ["Deschid [[jutjˈubul]] și [[sˈaɪturile]]"])
        self.assertEqual(pronounce("Închid laptopul"), ["Închid [[lˈeptopul]]"])

    def test_part_of_another_word_does_not_count(self):
        self.assertEqual(pronounce("wordpress, steamer"), ["wordpress, steamer"])

    def test_acronyms_count_only_in_capitals(self):
        self.assertEqual(pronounce("O firmă de AI din UE"), ["O firmă de [[eɪˈaɪ]] din [[uˈe]]"])

    def test_punctuation_stays_with_the_name(self):
        # Piper drops what follows a [[block]] directly: the question would lose its tone.
        self.assertEqual(pronounce("Pe WhatsApp, Facebook și Steam."), ["Pe [[wˈatsap,]] [[fˈeɪsbuk]] și [[stˈim.]]"])
        self.assertEqual(pronounce("Pornesc „Spotify”?"), ["Pornesc [[spˈotifaɪ?]]"])

    def test_words_next_to_a_name_do_not_stick_to_it(self):
        # Piper leaves a space around a block only if the text has one there.
        self.assertEqual(pronounce("Deschid „Spotify” acum"), ["Deschid [[spˈotifaɪ]] acum"])
        self.assertEqual(pronounce("În sesiunea claude-dot: gata"), ["În sesiunea [[klˈod]] dot: gata"])
        self.assertEqual(pronounce("pe Steam/Chrome"), ["pe [[stˈim]] / [[kɾˈom]]"])

    def test_the_next_sentence_is_spoken_separately(self):
        self.assertEqual(pronounce("Pornesc Spotify? Spune da. Gata."), ["Pornesc [[spˈotifaɪ?]]", "Spune da. Gata."])
        self.assertEqual(pronounce("Am terminat. Claude e gata."), ["Am terminat.", "[[klˈod]] e gata."])

    def test_only_sounds_the_voice_knows(self):
        for sounds in [*NAMES.values(), *ACRONYMS.values(), *SUFFIXES.values()]:
            self.assertLessEqual(set(sounds), KNOWN, sounds)

    def test_every_name_has_a_stress(self):
        for sounds in [*NAMES.values(), *ACRONYMS.values()]:
            self.assertIn("ˈ", sounds)


if __name__ == "__main__":
    unittest.main(verbosity=2)
