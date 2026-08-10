from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ProgressStore:
    path: Path
    completed_queries: set[str] = field(default_factory=set)
    processed_maps_urls: set[str] = field(default_factory=set)
    errors: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> "ProgressStore":
        progress_path = Path(path)
        if not progress_path.exists():
            return cls(path=progress_path)
        with progress_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return cls(
            path=progress_path,
            completed_queries=set(data.get("completed_queries", [])),
            processed_maps_urls=set(data.get("processed_maps_urls", [])),
            errors=list(data.get("errors", [])),
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "completed_queries": sorted(self.completed_queries),
            "processed_maps_urls": sorted(self.processed_maps_urls),
            "errors": self.errors[-1000:],
        }
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)

    def mark_query_completed(self, query_key: str) -> None:
        self.completed_queries.add(query_key)
        self.save()

    def mark_business_processed(self, maps_url: str) -> None:
        if maps_url:
            self.processed_maps_urls.add(maps_url)
            self.save()

    def record_error(self, scope: str, item: str, error: Exception | str) -> None:
        self.errors.append({"scope": scope, "item": item, "error": str(error)})
        self.save()

    def reset(self) -> None:
        self.completed_queries.clear()
        self.processed_maps_urls.clear()
        self.errors.clear()
        self.save()

