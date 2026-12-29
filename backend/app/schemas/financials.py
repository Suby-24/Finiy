from pydantic import BaseModel, ConfigDict, field_validator

from app.services.tickers import normalize_ticker


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str
    _normalize = field_validator("ticker")(normalize_ticker)
