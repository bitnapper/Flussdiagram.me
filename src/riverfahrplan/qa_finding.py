"""Neutral QA record shared by native adapters and reference checks."""
from dataclasses import dataclass


@dataclass(frozen=True)
class QaFinding:
    code: str
    message: str
    severity: str = "warning"
    wikidata_id: str | None = None
    object_type: str | None = None
    osm_id: int | None = None
    details: dict | None = None

    def as_dict(self):
        result = {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
        }
        for key in ("wikidata_id", "object_type", "osm_id", "details"):
            value = getattr(self, key)
            if value is not None:
                result[key] = value
        return result


