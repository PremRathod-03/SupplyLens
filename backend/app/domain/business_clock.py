from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class BusinessClock:
    effective_date: date
    timezone: str = "Asia/Kolkata"

    @property
    def effective_at(self) -> datetime:
        return datetime.combine(self.effective_date, time.min, ZoneInfo(self.timezone))

    def day(self, offset: int) -> date:
        from datetime import timedelta

        return self.effective_date + timedelta(days=offset)
