"""Does something look like a password or a login code?

This is a net with holes, not a guarantee. It leans towards holding too much:
a held item is not lost, the owner decides.
"""

import re
import unicodedata

_PASSWORD_WORD = (
    r"(?:pass ?words?|pass ?phrase|pass ?code|passwd|pwd|passwort|kennwort|contrase[nñ]a|mot de passe|senha|"
    r"api[ _-]?key|secret[ _-]?key|client[ _-]?secret|access[ _-]?key|(?:access|auth|bearer|api)[ _-]?token|"
    r"recovery (?:phrase|key|codes?)|seed phrase|backup codes?)"
)
_CODE_WORD = (
    r"(?:(?:verification|security|login|log-?in|sign-?in|one[ -]?time|access|authentication|authorization|"
    r"confirmation|2fa|two[ -]factor|pass)[ -]?(?:code|pin|password)|otp|\bpin(?: code| number)?\b|"
    r"\b(?:your|the) (?:[\w.-]{1,30} ){0,3}code\b|\bcode (?:is|to (?:log|sign))\b)"
)
_CODE = r"(?<![\w.,/-])(?:[A-Z]{1,3}-)?\d(?:[ -]?\d){3,7}(?![\w/-]|[.,]\d)"

_SIGNS = [
    ("a private key", r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY"),
    (
        "an access key",
        r"\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|sk-[\w-]{20,}|"
        r"[rs]k_live_\w{10,}|xox[abprs]-[\w-]{10,}|AIza[\w-]{30,}|eyJ[\w-]{10,}\.[\w-]{10,}\.)",
    ),
    ("a web address with a password in it", r"\b[a-z][a-z0-9+.-]{1,20}://[^\s/:@]{1,100}:[^\s/@]{1,100}@"),
    ("a password or key", rf"(?i:{_PASSWORD_WORD}['\"]?(?: is|\s?[:=]|\s?->)\s{{0,5}}\S)"),
    ("a password or key", rf"(?i:{_PASSWORD_WORD})\s{{1,3}}(?=[^\s\d]{{0,40}}\d)(?=[^\sA-Za-z]{{0,40}}[A-Za-z])\S{{6,}}"),
    ("a login code", rf"(?i:{_CODE_WORD})[^\n]{{0,60}}?(?:\n\s{{0,20}})?{_CODE}"),
    ("a login code", rf"{_CODE}[^\n]{{0,40}}?(?i:{_CODE_WORD})"),
]
_SIGNS = [(name, re.compile(pattern)) for name, pattern in _SIGNS]


def looks_secret(text):
    """Return what it looks like, or None. Never returns the secret itself."""
    text = unicodedata.normalize("NFKC", text)
    # Invisible characters inside a word would hide it from the patterns.
    text = re.sub("[\u00ad\u200b-\u200f\u2060\ufeff]", "", text)
    for name, pattern in _SIGNS:
        if pattern.search(text):
            return name
    return None
