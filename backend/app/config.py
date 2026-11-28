"""Configurazione dell'applicazione, letta da variabili d'ambiente e da `.env`.

Il file `.env` sta nella radice del repository (accanto a `.env.example`),
non dentro `backend/`, cosi' resta unico per backend e strumenti di deploy.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./famiglia.db"

    # Web Push (Fase 4). Si generano con `python -m app.push keys`; la privata
    # sta solo nel .env. Vuoti = notifiche spente, e l'app funziona lo stesso.
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    @property
    def push_enabled(self) -> bool:
        """Unico interruttore delle notifiche: o ci sono tutte e tre, o niente push."""
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)


@lru_cache
def get_settings() -> Settings:
    return Settings()
