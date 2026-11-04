import os
from typing import Any
from urllib.parse import urlsplit

import httpx

from models.pr_context import PRContext
from models.pr_file import PRFile


class GitHubClient:
    BASE_URL = "https://api.github.com"
    MAX_ARCHIVE_BYTES = 250 * 1024 * 1024

    def __init__(self, token: str | None = None) -> None:
        self.token = token or os.getenv("GITHUB_TOKEN") or os.getenv("github_token")
        if not self.token:
            raise RuntimeError("GITHUB_TOKEN is required to use the GitHub API.")
        self.headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def get_pull_request(
        self, owner: str, repo: str, pr_number: int
    ) -> dict[str, Any]:
        url = f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}"
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=self.headers, timeout=30.0)
        response.raise_for_status()
        return response.json()

    async def get_pr_files(
        self, owner: str, repo: str, pr_number: int
    ) -> list[PRFile]:
        url = f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}/files"
        all_files: list[dict[str, Any]] = []
        page = 1

        async with httpx.AsyncClient() as client:
            while True:
                response = await client.get(
                    url,
                    headers=self.headers,
                    params={"page": page, "per_page": 100},
                    timeout=30.0,
                )
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, list):
                    raise RuntimeError("GitHub returned an invalid pull request file list.")
                all_files.extend(data)
                if len(data) < 100:
                    break
                page += 1

        return [
            PRFile(
                filename=file["filename"],
                status=file["status"],
                additions=file["additions"],
                deletions=file["deletions"],
                changes=file["changes"],
                patch=file.get("patch"),
                patch_available=bool(file.get("patch")),
            )
            for file in all_files
        ]

    async def get_pr_source_archive(self, pr_context: PRContext) -> bytes:
        url = (
            f"{self.BASE_URL}/repos/{pr_context.owner}/{pr_context.repo}"
            f"/tarball/{pr_context.head_sha}"
        )
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(120.0),
        ) as client:
            archive_url = await self._download_archive_response(
                client,
                url,
                headers=self.headers,
            )
            if not archive_url:
                raise RuntimeError(
                    "GitHub did not provide a source archive redirect."
                )
            parsed_url = urlsplit(archive_url)
            if (
                parsed_url.scheme != "https"
                or parsed_url.hostname != "codeload.github.com"
            ):
                raise RuntimeError(
                    "GitHub returned an unexpected source archive host."
                )
            chunks = await self._download_archive_chunks(
                client,
                archive_url,
            )
        if not chunks:
            raise RuntimeError("GitHub returned an empty source archive.")
        return b"".join(chunks)

    async def _download_archive_response(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        headers: dict[str, str],
    ) -> str:
        async with client.stream(
            "GET",
            url,
            headers=headers,
            follow_redirects=False,
        ) as response:
            if response.is_redirect:
                location = response.headers.get("Location")
                if not location:
                    raise RuntimeError(
                        "GitHub returned a source archive redirect without a location."
                    )
                return location
            response.raise_for_status()
            raise RuntimeError(
                "GitHub returned a source archive without redirecting to codeload."
            )

    async def _download_archive_chunks(
        self,
        client: httpx.AsyncClient,
        url: str,
    ) -> list[bytes]:
        chunks: list[bytes] = []
        received_bytes = 0
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    declared_size = int(content_length)
                except ValueError as exc:
                    raise RuntimeError(
                        "GitHub returned an invalid archive size."
                    ) from exc
                if (
                    declared_size < 0
                    or declared_size > self.MAX_ARCHIVE_BYTES
                ):
                    raise RuntimeError(
                        "Pull request source archive exceeds the size limit."
                    )
            async for chunk in response.aiter_bytes():
                received_bytes += len(chunk)
                if received_bytes > self.MAX_ARCHIVE_BYTES:
                    raise RuntimeError(
                        "Pull request source archive exceeds the size limit."
                    )
                chunks.append(chunk)
        return chunks

    async def create_review(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        commit_id: str,
        comments: list[dict[str, Any]],
        body: str,
    ) -> dict[str, Any]:
        url = f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}/reviews"
        payload = {
            "commit_id": commit_id,
            "event": "COMMENT",
            "body": body,
            "comments": comments,
        }
        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                json=payload,
                headers=self.headers,
                timeout=30.0,
            )
        response.raise_for_status()
        return response.json()
