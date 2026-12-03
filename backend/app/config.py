from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str = ""
    llm_model: str = "gemini/gemini-2.5-flash"

    serper_api_key: str = ""
    apollo_api_key: str = ""
    hunter_api_key: str = ""

    database_path: str = "data/prospector.db"
    cors_origins: str = "http://localhost:5173"
    app_api_key: str = ""
    enrich_workers: int = 4


    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/gmail/callback"
    token_encryption_key: str = ""
    frontend_url: str = "http://localhost:5173"
    public_base_url: str = "http://localhost:8000"
    run_scheduler: bool = True

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
