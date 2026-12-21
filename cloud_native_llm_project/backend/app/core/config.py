from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    # xAI Grok configuration
    xai_api_key: str = ""
    xai_model: str = "grok-4.7"
    xai_base_url: str = "https://api.x.ai/v1"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
    anthropic_base_url: str = "https://api.anthropic.com/v1"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_provider_order: str = "groq,openai,anthropic,gemini,xai"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173"
    cors_origin_regex: str = r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$"
    workspace_root: str = "../generated_runs"
    default_deploy_target: str = "local-k8s"
    kube_namespace: str = "llm-cloud-native"
    aws_region: str = "ap-south-1"
    aws_profile: str = ""

    # Resolve dotenv files independently of the directory used to start Uvicorn.
    # Process environment variables still take precedence over both files.
    model_config = SettingsConfigDict(
        env_file=(PROJECT_DIR / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("xai_api_key", "groq_api_key", "openai_api_key", "anthropic_api_key", "gemini_api_key", mode="before")
    @classmethod
    def normalize_xai_key(cls, value):
        key = str(value or "").strip().strip('"').strip("'")
        if key.lower().startswith("bearer "):
            key = key[7:].strip()
        return key

    @property
    def llm_provider(self) -> str:
        providers = self.llm_providers
        return providers[0]["name"] if providers else "None"

    @property
    def llm_api_key(self) -> str:
        providers = self.llm_providers
        return providers[0]["api_key"] if providers else ""

    @property
    def llm_model(self) -> str:
        providers = self.llm_providers
        return providers[0]["model"] if providers else ""

    @property
    def llm_base_url(self) -> str:
        providers = self.llm_providers
        return providers[0]["base_url"] if providers else ""

    @property
    def llm_prices(self) -> tuple[float | None, float | None]:
        providers = self.llm_providers
        return providers[0]["prices"] if providers else (None, None)

    @property
    def llm_providers(self) -> list[dict]:
        """Configured providers in deterministic failover order; secrets never leave the backend."""
        catalog = {
            "groq": ("Groq", self.groq_api_key, self.groq_model, self.groq_base_url, (0.075, 0.30), "https://console.groq.com/docs/models"),
            "openai": ("OpenAI", self.openai_api_key, self.openai_model, self.openai_base_url, (0.40, 1.60), "https://openai.com/api/pricing/"),
            "anthropic": ("Anthropic Claude", self.anthropic_api_key, self.anthropic_model, self.anthropic_base_url, (3.0, 15.0), "https://www.anthropic.com/pricing"),
            "gemini": ("Google Gemini", self.gemini_api_key, self.gemini_model, self.gemini_base_url, (0.30, 2.50), "https://ai.google.dev/gemini-api/docs/pricing"),
            "xai": ("xAI", self.xai_api_key, self.xai_model, self.xai_base_url, (2.0, 6.0), "https://docs.x.ai/developers/pricing"),
        }
        result = []
        seen = set()
        for key in [x.strip().lower() for x in self.llm_provider_order.split(",")]:
            if key in catalog and key not in seen:
                seen.add(key)
                name, api_key, model, base_url, prices, pricing_url = catalog[key]
                if api_key:
                    result.append({"id": key, "name": name, "api_key": api_key, "model": model, "base_url": base_url, "prices": prices, "pricing_url": pricing_url})
        return result

    @property
    def workspace_path(self) -> Path:
        p = Path(self.workspace_root)
        if not p.is_absolute():
            p = (Path(__file__).resolve().parents[2] / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]


settings = Settings()
