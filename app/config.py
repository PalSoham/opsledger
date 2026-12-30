"""Central configuration loaded from environment variables."""

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str
    db_path: str
    max_agent_steps: int
    app_host: str
    app_port: int


def get_settings() -> Settings:
    """Read application settings from the environment with safe defaults."""
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        db_path=os.getenv("DB_PATH", "data/opsledger.db").strip(),
        max_agent_steps=int(os.getenv("MAX_AGENT_STEPS", "6")),
        app_host=os.getenv("APP_HOST", "0.0.0.0").strip(),
        app_port=int(os.getenv("APP_PORT", "8000")),
    )


settings = get_settings()
