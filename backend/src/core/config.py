from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import BaseModel, Field


class ToleranceConfig(BaseModel):
    """Tolerances used by the rule engine (O1).

    The rule engine is the *reference* implementation the agent is measured
    against, so its configuration must be explicit and reproducible.
    """

    # Absolute quantity tolerance (units). 0 = exact match required.
    quantity_tolerance: float = 0.0
    # Relative quantity tolerance (fraction of ordered quantity).
    quantity_tolerance_pct: float = 0.0
    # Relative unit price tolerance (fraction). 0.02 = 2%.
    price_tolerance_pct: float = 0.02
    # Absolute amount tolerance (currency units) applied to line totals.
    amount_tolerance: float = 0.01
    # Relative tax rate tolerance (fraction).
    tax_tolerance_pct: float = 0.001
    # Total invoice amount above which a human must always validate.
    escalation_threshold_amount: float = 5000.0


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str

    # --- Object storage (S3 / MinIO) ---
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET: str = "invoiceflow"
    MINIO_USE_SSL: bool = False

    # CORS - can be "*" for all origins, or comma-separated list
    CORS_ORIGINS: str = "*"

    # Environment
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # File upload
    MAX_FILE_SIZE: int = 50 * 1024 * 1024  # 50MB
    MAX_PAGES: int = 100
    ALLOWED_EXTENSIONS: list[str] = [".pdf", ".docx"]

    # --- LLM (multimodal, tool calling) -------------------------------------
    # Any OpenAI-compatible endpoint works (MiniMax, OpenAI, OpenRouter, vLLM...).
    LLM_BASE_URL: str = "https://api.minimax.io/v1"
    LLM_API_KEY: str | None = None
    LLM_MODEL: str = "MiniMax-M3.1-Flash"
    LLM_TIMEOUT: int = 180
    LLM_MAX_TOKENS: int = 4096
    LLM_TEMPERATURE: float = 0.0
    # Prompt version is stamped on every decision so the evaluation stays reproducible.
    PROMPT_VERSION: str = "v1"
    # Set to false to run the whole pipeline without any LLM call (CI / offline).
    LLM_ENABLED: bool = True
    # "real" : appel HTTP a l'endpoint OpenAI-compatible.
    # "mock" : LLM simule deterministe, sans reseau ni cle (demo hors ligne et
    #          integration continue). Les executions simulees sont marquees
    #          "mock-simulation" : elles valident la chaine, pas le gain O4.
    LLM_MODE: str = "real"

    # --- Langfuse (traces + costs) ------------------------------------------
    LANGFUSE_ENABLED: bool = False
    LANGFUSE_PUBLIC_KEY: str | None = None
    LANGFUSE_SECRET_KEY: str | None = None
    LANGFUSE_HOST: str = "http://langfuse:3000"

    # --- Rule engine tolerances ---------------------------------------------
    TOLERANCE_QUANTITY: float = 0.0
    TOLERANCE_QUANTITY_PCT: float = 0.0
    TOLERANCE_PRICE_PCT: float = 0.02
    TOLERANCE_AMOUNT: float = 0.01
    TOLERANCE_TAX_PCT: float = 0.001
    ESCALATION_THRESHOLD_AMOUNT: float = 5000.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        # Stale variables from an older .env must not break startup.
        extra="ignore",
    )

    @property
    def tolerances(self) -> ToleranceConfig:
        return ToleranceConfig(
            quantity_tolerance=self.TOLERANCE_QUANTITY,
            quantity_tolerance_pct=self.TOLERANCE_QUANTITY_PCT,
            price_tolerance_pct=self.TOLERANCE_PRICE_PCT,
            amount_tolerance=self.TOLERANCE_AMOUNT,
            tax_tolerance_pct=self.TOLERANCE_TAX_PCT,
            escalation_threshold_amount=self.ESCALATION_THRESHOLD_AMOUNT,
        )

    @property
    def llm_ready(self) -> bool:
        """Vrai si le bras « règles + agent » de l'évaluation peut s'exécuter."""
        if not self.LLM_ENABLED:
            return False
        if str(self.LLM_MODE).strip().lower() == "mock":
            return True
        return bool(self.LLM_API_KEY)


settings = Settings()
