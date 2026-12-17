from pathlib import Path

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
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
