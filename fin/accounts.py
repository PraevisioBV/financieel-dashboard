"""Password and name rules (same as AmbuMetric's gebruikers.py)."""
from __future__ import annotations

import re

import bcrypt

MIN_PW = 12


class Fout(Exception):
    def __init__(self, status: int, tekst: str):
        super().__init__(tekst)
        self.status, self.tekst = status, tekst


def check_password(pw: str, email: str) -> None:
    if len(pw) < MIN_PW:
        raise Fout(400, f"Het wachtwoord moet minstens {MIN_PW} tekens lang zijn")
    if len(pw.encode()) > 72:  # bcrypt limit
        raise Fout(400, "Het wachtwoord is te lang (max. 72 tekens)")
    if email.split("@")[0].lower() in pw.lower():
        raise Fout(400, "Het wachtwoord mag je e-mailadres niet bevatten")


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def naamdeel(v) -> str | None:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    if len(s) > 50 or re.search(r"[<>;]", s):
        raise Fout(400, "Ongeldige naam")
    return s or None
