from pydantic import BaseModel


class PRContext(BaseModel):
    owner: str
    repo: str
    pr_number: int
    base_branch: str
    head_branch: str
    head_sha: str