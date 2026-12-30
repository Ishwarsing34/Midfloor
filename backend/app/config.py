from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    livekit_url: str
    livekit_api_key: str
    livekit_api_secret: str
    database_url: str
    session_secret: str
    agent_service_token: str
    key_encryption_key: str

    web_origins: str = "http://localhost:3010"
    trust_proxy: bool = False
    llm_provider: Literal["google", "groq", "anthropic", "openai"] = "google"
    claude_model: str = "claude-haiku-5-5"
    gemini_model: str = "gemini-3.1-flash-lite"
    openai_model: str = "gpt-5.4-mini"
    groq_model: str = "openai/gpt-oss-120b"

    session_hours: int = 24
    free_calls_per_session: int = 3
    calls_per_session: int = 10
    sessions_per_network_per_day: int = 40
    daily_call_cap: int = 40
    max_concurrent_calls: int = 4
    call_limit_seconds: int = 300

    alert_seconds: float = 20
    alert_rounds: int = 2
    join_seconds: float = 45
    offer_seconds: float = 45
    safety_check_seconds: float = 3
    contradiction_seconds: float = 15
    # Longest a live call may go without a clear answer to the safety question.
    safety_deadline_seconds: float = 75
    # LiveKit Cloud's free plan can take 20 s to start a sleeping agent.
    agent_join_seconds: float = 40
    agent_silence_seconds: float = 8
    # Extra patience before the first heartbeat: on a busy computer Asha can take 15 s to start speaking.
    agent_start_seconds: float = 30
    key_minutes: int = 30

    def model_for(self, provider: str) -> str:
        return {
            "anthropic": self.claude_model,
            "google": self.gemini_model,
            "openai": self.openai_model,
            "groq": self.groq_model,
        }[provider]


settings = Settings()
