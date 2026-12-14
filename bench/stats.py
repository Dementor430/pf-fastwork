import dataclasses
import statistics


@dataclasses.dataclass(frozen=True)
class Summary:
    runs: int
    median: float
    low: float
    high: float

    @property
    def spread_percent(self):
        return 100 * (self.high - self.low) / self.median if self.median else 0.0


def summarize(values):
    if not values:
        raise ValueError("no values to summarize")
    return Summary(runs=len(values), median=statistics.median(values), low=min(values), high=max(values))
