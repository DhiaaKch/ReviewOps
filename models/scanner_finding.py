from pydantic import BaseModel


class ScannerFinding(BaseModel):
    scanner: str
    rule_id: str
    title: str
    description: str
    severity: str
    file: str | None = None
    line: int | None = None
    cve: str | None = None
    fingerprint: str
