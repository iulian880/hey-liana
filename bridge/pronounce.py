"""How the Romanian Piper voice should say foreign names.

espeak-ng, which turns text into sounds for Piper, reads "Facebook" as "facheboc". A name from
these tables is replaced by its sounds (IPA), which Piper takes between [[ and ]].
To add a name, use only sounds the voice knows (test_pronounce.py checks) and mark the stress with ˈ.
"""

from __future__ import annotations

import re

NAMES = {
    # apps and devices
    "Liana": "liˈana", "Jarvis": "dʒˈarvis", "Claude": "klˈod", "Code": "kˈod", "ChatGPT": "tʃˈet dʒipitˈi",
    "Spotify": "spˈotifaɪ", "YouTube": "jutjˈub", "Netflix": "nˈetfliks", "TikTok": "tˈiktok",
    "WhatsApp": "wˈatsap", "Facebook": "fˈeɪsbuk", "Steam": "stˈim", "GitHub": "ɡˈithab",
    "Chrome": "kɾˈom", "Firefox": "fˈaɪərfoks", "Edge": "ˈedʒ", "Gmail": "dʒˈimeɪl",
    "Windows": "wˈindoʊs", "Word": "wˈərd", "Excel": "ˈeksel", "PowerPoint": "pˈaʊərpɔɪnt",
    "Outlook": "ˈaʊtluk", "Teams": "tˈims", "Photoshop": "fˈotoʃop", "Visual Studio": "vˈiʒual stˈudio",
    "Python": "pˈaɪton", "README": "rˈidmi", "README.md": "rˈidmi pˈunkt ˌemdˈe",
    # where the news comes from
    "Digi": "dˈidʒi", "Digi24": "dˈidʒi dˈouˌəzetʃʲʃipˈatɾu", "HotNews": "hˈot njˈus", "News": "njˈus",
    "News.ro": "njˈus pˈunkt rˈo", "Euronews": "ˌeuronjˈus", "Reuters": "rˈɔɪtərs",
    "Bloomberg": "blˈumberɡ", "Guardian": "ɡˈardian", "Wall Street": "wˈol stɾˈit",
    # everyday words
    "laptop": "lˈeptop", "browser": "bɾˈaʊzər", "playlist": "plˈeɪlist", "download": "dˈaʊnloʊd",
    "update": "ˈapdeɪt", "backup": "bˈekap", "bug": "bˈaɡ", "screenshot": "skɾˈinʃot",
    "email": "ˈimeɪl", "e-mail": "ˈimeɪl", "mail": "mˈeɪl", "site": "sˈaɪt", "online": "onlˈaɪn",
    "weekend": "wˈikend", "Wi-Fi": "wˈaɪfaɪ", "WiFi": "wˈaɪfaɪ", "Bluetooth": "blˈutut",
}
ACRONYMS = {                                             # in capitals only: "ai" is also a Romanian word
    "AI": "eɪˈaɪ", "IT": "aɪtˈi", "UE": "uˈe", "SUA": "sˈua", "USB": "uˌesbˈe",
}
SUFFIXES = {
    "ul": "ul", "ului": "uluɪ", "uri": "urʲ", "urile": "urile", "urilor": "urilor",
    "e": "e", "ele": "ele", "elor": "elor",
}

_SOUNDS = {name.lower(): sounds for name, sounds in {**NAMES, **ACRONYMS}.items()}


def _any(words: dict[str, str]) -> str:
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_NAME = re.compile(
    rf"[„“\"'«(]*(?<!\w)(?P<name>{_any(_SOUNDS)})(?:-?(?P<suffix>{_any(SUFFIXES)}))?(?!\w)"
    r"[”\"'»)]*(?:(?P<mark>[.,?!:;]+)(?!\w)|-(?=\w))?", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.?!]\]\])\s+|(?<=[.?!])\s+(?=\[\[)")


def pronounce(text: str) -> list[str]:
    """The text in pieces, to be spoken one after the other.

    Piper joins a [[block]] to the sentence before it and drops the punctuation right after it.
    So the punctuation goes inside the block, and the text is cut where a sentence ends next to one.
    """
    def sounds(match: re.Match[str]) -> str:
        name, suffix, mark = match["name"], match["suffix"], match["mark"]
        if name.upper() in ACRONYMS and not name.isupper():
            return match[0]
        return f"[[{_SOUNDS[name.lower()]}{SUFFIXES[suffix.lower()] if suffix else ''}{mark or ''}]]"

    text = _NAME.sub(sounds, text)
    text = re.sub(r"(?<=\S)(?=\[\[)|(?<=\]\])(?=\S)", " ", text)
    return [piece for piece in _SENTENCE_END.split(text) if piece]
