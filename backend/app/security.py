"""Segreti dell'accesso: chiavi monouso e token dispositivo.

Sul server si conservano solo gli hash SHA-256 (`Device.key_hash`,
`Device.token_hash`). Basta SHA-256 semplice, non bcrypt/argon2: chiave e
token sono casuali ad alta entropia, non password scelte da persone, e la
ricerca per hash con indice unico richiede un hash deterministico.
Dettagli e motivazioni in docs/accesso.md.
"""

import hashlib
import secrets

# 30 simboli senza ambigui (niente 0/O, 1/I/L, U): la chiave la digita una persona.
KEY_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
KEY_LENGTH = 16  # ~78 bit di casualita'
KEY_GROUP = 4  # stampata come ABCD-EFGH-JKLM-NPQR


def hash_secret(secret: str) -> str:
    """Hash esadecimale (64 caratteri) di chiave o token."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def generate_key() -> str:
    """Chiave monouso, gia' normalizzata (senza trattini)."""
    return "".join(secrets.choice(KEY_ALPHABET) for _ in range(KEY_LENGTH))


def format_key(key: str) -> str:
    """Da 'ABCDEFGHJKLMNPQR' a 'ABCD-EFGH-JKLM-NPQR', per la stampa e la lettura a voce."""
    return "-".join(key[i : i + KEY_GROUP] for i in range(0, len(key), KEY_GROUP))


def normalize_key(raw: str) -> str | None:
    """Accetta minuscole, spazi e trattini; None se il risultato non e' una chiave possibile."""
    key = raw.upper().replace("-", "").replace(" ", "")
    if len(key) != KEY_LENGTH or any(c not in KEY_ALPHABET for c in key):
        return None
    return key


def generate_token() -> str:
    """Token persistente del dispositivo: 43 caratteri URL-safe, 256 bit."""
    return secrets.token_urlsafe(32)
