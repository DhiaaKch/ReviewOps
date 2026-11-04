from pydantic import BaseModel 
from typing import Literal
class Finding(BaseModel):
    file_path: str
    line: int
    severity: Literal["low", "medium", "high", "critical"]
    category: Literal["bug", "security", "performance", "style", "test"]
    message: str
    suggestion: str | None = None