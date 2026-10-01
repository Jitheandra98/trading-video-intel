"""Application configuration.

All settings come from environment variables (prefix ``TVIE_``) or a ``.env`` file.
API keys are read from their conventional names (``ANTHROPIC_API_KEY``, ``OPENAI_API_KEY``)
and are never logged.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TVIE_",
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- storage -------------------------------------------------------
    data_dir: Path = PROJECT_ROOT / "data"
    database_url: str = ""  # default: sqlite:///<data_dir>/tvie.db

    # ---- providers -----------------------------------------------------
    transcription_provider: Literal["faster_whisper", "openai", "none"] = "faster_whisper"
    whisper_model: str = "small.en"
    whisper_compute_type: str = "int8"
    whisper_device: str = "cpu"
    ocr_provider: Literal["rapidocr", "none"] = "rapidocr"
    vision_provider: Literal["heuristic", "anthropic"] = "heuristic"
    llm_provider: Literal["none", "anthropic"] = "none"
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "medium"

    # API keys use their conventional (unprefixed) names.
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")

    # ---- frame sampling --------------------------------------------------
    frame_interval_sec: float = 5.0          # baseline interval sampling
    scene_change_threshold: float = 0.30     # fraction of changed pixels (downscaled) that marks a scene change
    scan_fps: float = 2.0                    # analysis fps for change detection
    phash_dedupe_distance: int = 6           # Hamming distance at/below which frames are near-duplicates
    max_frames_per_video: int = 600
    frame_max_width: int = 1600

    # ---- confidence thresholds -----------------------------------------
    min_event_confidence: float = 0.35
    min_ocr_confidence: float = 0.6
    min_chart_confidence: float = 0.5

    # ---- backtesting ---------------------------------------------------
    min_sample_size: int = 30
    bootstrap_iterations: int = 2000
    random_seed: int = 7

    # ---- misc ----------------------------------------------------------
    max_upload_mb: int = 4096
    max_video_minutes: float = 180.0       # URL ingest skips longer videos
    url_max_height: int = 1080             # download resolution cap for URL ingest
    log_json: bool = False
    pipeline_workers: int = 1

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'tvie.db').as_posix()}"

    def path(self, *parts: str) -> Path:
        p = self.data_dir.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def videos_dir(self) -> Path:
        return self.path("videos")

    @property
    def cache_dir(self) -> Path:
        return self.path("cache")


@lru_cache
def get_settings() -> Settings:
    return Settings()
