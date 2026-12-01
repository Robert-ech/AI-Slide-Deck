"""Everything a metric module needs, built once per company."""
from dataclasses import dataclass

from .config import Config
from .facts import FactStore
from .periods import Calendar, Period


@dataclass
class Context:
    store: FactStore
    cal: Calendar
    cfg: Config
    columns: list[Period]   # key-table columns: last fy_columns fiscal years + LTM
    trend: list[Period]     # last trend_years fiscal years
    kind: str               # "operating" | "financial"
    headline: Period        # latest fiscal year (or LTM when cfg.show_ltm)

    @classmethod
    def build(cls, raw: dict, cfg: Config = Config()) -> "Context":
        store = FactStore(raw)
        cal = Calendar(store, cfg)
        if cfg.show_ltm:
            fys = [p for p in cal.fiscal_years if p.end != cal.ltm.end]  # skip the FY that LTM mirrors
            columns = fys[-cfg.fy_columns:] + [cal.ltm]
        else:
            columns = cal.fiscal_years[-cfg.fy_columns:] or [cal.ltm]
        headline = columns[-1]
        sic = str(store.company.get("sic") or "0")
        kind = "financial" if sic.isdigit() and 6000 <= int(sic) <= 6799 else "operating"
        return cls(store, cal, cfg, columns, cal.fiscal_years[-cfg.trend_years:], kind, headline)

    def balance_date(self, period: Period) -> str | None:
        return period.end
