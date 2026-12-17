import json
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DATA = Path(__file__).resolve().parent.parent.parent / "data"


class Settings(BaseSettings):
    """
    Everything the server reads from the environment. Outside a container the data directory sits
    beside the sources and is gitignored; the image points it at the mounted volume. The default
    database is the development container started by `./toolchain.sh db-up`.
    """

    data_dir: Path = _DATA
    database_url: str = "postgresql+psycopg://pandaemonium:pandaemonium@localhost:5433/pandaemonium"
    cors_origins: str = ""
    card_sync_hours: int = 24
    tag_sync_hours: int = 168
    job_check_seconds: int = 3600
    image_sync_hours: int = 24
    text_sync_hours: int = 24
    text_embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_model: str = "Qdrant/Unicom-ViT-B-32"
    recognition_min_margin: float = 0.05
    card_languages: str = "en,de"
    ocr_enabled: bool = True
    ocr_min_similarity: float = 0.75
    ocr_strong_similarity: float = 0.9
    combos_enabled: bool = True
    captures_enabled: bool = True
    analysis_targets: Path | None = None
    rtc_ice_servers: str = '[{"urls": "stun:stun.cloudflare.com:3478"}]'

    model_config = SettingsConfigDict(env_file=".env")

    @property
    def card_data_dir(self) -> Path:
        return self.data_dir / "scryfall"

    @property
    def captures_dir(self) -> Path:
        return self.data_dir / "captures"

    @property
    def model_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def languages(self) -> list[str]:
        """The languages whose printings the card sync imports, English always among them."""
        return sorted({"en"} | {code.strip().lower() for code in self.card_languages.split(",") if code.strip()})

    @property
    def ice_servers(self) -> list[dict]:
        """
        The ICE servers a paired phone and page use to find each other for the live picture, as the
        browser's RTCPeerConnection takes them.
        """
        return json.loads(self.rtc_ice_servers)

    @field_validator("rtc_ice_servers")
    @classmethod
    def _readable_ice_servers(cls, value: str) -> str:
        """Refuses an RTC_ICE_SERVERS that is not a JSON list of servers with `urls`, so a typo stops the start instead of the picture."""
        try:
            servers = json.loads(value)
        except ValueError as error:
            raise ValueError("RTC_ICE_SERVERS is no JSON") from error
        if not isinstance(servers, list) or not all(
                isinstance(server, dict) and isinstance(server.get("urls"), (str, list)) for server in servers):
            raise ValueError("RTC_ICE_SERVERS must be a list of objects with urls")
        return value

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
