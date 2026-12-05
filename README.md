<p align="center">
  <img width="477" height="477" alt="image" src="https://github.com/user-attachments/assets/303bbbf0-e8cf-4b59-921c-1a2d25731bf2" />
</p>

# ReviewOps

ReviewOps automates code review for GitHub pull requests. For every relevant
event, the application verifies the webhook signature, retrieves the pull
request context and modified files, runs isolated security scanners, and
publishes the findings on the pull request. If the scanners find no problems,
ReviewOps requests a structured review from the configured language model.

> ReviewOps is a review assistance tool. Findings must be verified by a
> developer and do not replace human code review.

## Screenshots

![ReviewOps screenshot 1](./pics/Capture%20d%27%C3%A9cran%202026-12-05%20054016.png)

![ReviewOps screenshot 2](./pics/Capture%20d%27%C3%A9cran%202026-12-05%20054027.png)

![ReviewOps screenshot 3](./pics/Capture%20d%27%C3%A9cran%202026-12-05%20054047.png)

![ReviewOps screenshot 4](./pics/Capture%20d%27%C3%A9cran%202026-12-05%20054300.png)

![ReviewOps screenshot 5](./pics/e07a1836-06bc-4740-945d-4407cc1b6c18.png)

## Features

- Receives and validates GitHub webhooks with HMAC-SHA256 signatures.
- Processes opened, reopened, synchronized, and ready-for-review pull requests.
- Runs Semgrep, Trivy, and CodeQL security analysis in an isolated Docker container.
- Generates structured reviews through OpenAI or an OpenAI-compatible provider,
  including Google AI Studio.
- Publishes review findings with deduplication and publication lifecycle tracking.
- Supports SQLite by default and PostgreSQL.
- Provides API and recovery-scheduler health checks.

## Prerequisites

- Python **3.14** and [uv](https://docs.astral.sh/uv/).
- Docker installed and running, required to run the scanners.
- A GitHub App or token with the required repository permissions.
- An API key for the selected language model provider.
- An HTTPS endpoint accessible from GitHub for production webhooks.

## Local installation and startup

1. Clone the repository and enter the project directory:

   ```powershell
   git clone https://github.com/DhiaaKch/ReviewOps.git
   cd ReviewOps
   ```

2. Install the dependencies, including the development dependencies:

   ```powershell
   uv sync --group dev
   ```

3. Create the local configuration file and enter your credentials:

   ```powershell
   Copy-Item .env.example .env
   ```

   Git ignores `.env`. Never commit a GitHub token, LLM API key, or webhook secret.

4. Build the scanner image from the repository root:

   ```powershell
   docker build -t reviewops-scanner:dev .\scanner
   ```

   This downloads the scanning tools and databases. It requires network access
   and may take several minutes.

5. Start the API:

   ```powershell
   uv run fastapi dev main.py
   ```

   The application is available at `http://127.0.0.1:8000`. Check it with
   `http://127.0.0.1:8000/health`, or open
   `http://127.0.0.1:8000/docs` for the interactive API documentation.

For a POSIX shell, replace `Copy-Item` with `cp .env.example .env` and use
`./scanner` instead of `.\scanner`.

## Configuration

Complete `.env` before starting the application:

| Variable | Required | Description |
| --- | --- | --- |
| `GITHUB_TOKEN` | Yes | Token used to read pull requests and publish reviews. |
| `GITHUB_WEBHOOK_SECRET` | Yes | Shared secret used to verify GitHub webhook signatures. |
| `LLM_API_KEY` | Yes | API key for the selected model provider. |
| `LLM_PROVIDER` | No | Provider. Use `google` for Google AI Studio. OpenAI is used by default. |
| `LLM_BASE_URL` | No | Custom URL for an OpenAI-compatible API. For Google AI Studio: `https://generativelanguage.googleapis.com/v1beta/openai/`. |
| `LLM_MODEL` | No | Model to use. Default: `gpt-4o-mini` (or `gemini-3.5-flash-lite` with `LLM_PROVIDER=google`). |
| `DATABASE_URL` | No | Async SQLAlchemy URL. Default: `sqlite+aiosqlite:///./reviewops.db`. |
| `SCANNER_IMAGE` | No | Docker scanner image. Default: `reviewops-scanner:dev`. |
| `ENABLE_NGROK` | No | Set to `true` to create an ngrok tunnel during startup. |
| `NGROK_AUTHTOKEN` | When ngrok is enabled | ngrok authentication token. |
| `NGROK_PORT` | No | Local port exposed by ngrok. The FastAPI server in this guide uses `8000`. |
| `NGROK_DOMAIN` | No | Reserved ngrok domain, if available. |
| `QDRANT_URL` | No | Endpoint for the experimental semantic deduplicator. Default: `http://localhost:6333`. |
| `QDRANT_COLLECTION` | No | Qdrant collection name. Default: `reviewops_findings`. |

`QDRANT_URL` and `QDRANT_COLLECTION` belong to the experimental semantic
deduplicator, which is not integrated into the main pull request workflow.
Qdrant is not required to start ReviewOps.

For PostgreSQL, provide a URL such as:

```text
postgresql://user:password@host:5432/reviewops
```

The asynchronous driver is selected automatically. On first startup, the
application creates missing tables. `create_all()` does not modify existing
tables. For an existing PostgreSQL database that already contains
`finding_fingerprints`, apply
[`migrations/20261014_add_finding_publication_lifecycle.sql`](./migrations/20261014_add_finding_publication_lifecycle.sql)
before deployment.

## Expose ReviewOps with ngrok for development

ngrok creates a temporary public HTTPS URL for an application running locally.
It is useful for receiving GitHub webhooks during development, but it does not
replace a permanent production HTTPS deployment.

### 1. Install ngrok

Install ngrok on Windows with
[Winget](https://learn.microsoft.com/windows/package-manager/winget/) or
[Chocolatey](https://chocolatey.org/):

```powershell
winget install Ngrok.Ngrok
ngrok version
```

Create an account at <https://dashboard.ngrok.com>, then retrieve your
authentication token from **Your Authtoken**. Treat this token as a secret:
do not publish it in the repository or in screenshots.

### 2. Configure the tunnel

Add the following variables to `.env`:

```dotenv
ENABLE_NGROK=true
NGROK_AUTHTOKEN=your-ngrok-token
NGROK_PORT=8000
NGROK_DOMAIN=
```

- `ENABLE_NGROK=true` enables automatic tunnel creation during startup.
- `NGROK_AUTHTOKEN` is required to open the tunnel.
- `NGROK_PORT` must match the port used by FastAPI.
- `NGROK_DOMAIN` can remain empty to create a random ngrok URL. To use a
  reserved domain, enter only the domain name, not `https://`.

If ngrok is enabled without `NGROK_AUTHTOKEN`, ReviewOps starts normally and
logs a warning instead of creating a tunnel.

### 3. Start FastAPI

From the project root, run:

```powershell
uv run fastapi dev main.py
```

The server listens on port `8000`. During startup, ReviewOps calls the ngrok
SDK integration and writes the public URL to the logs, for example:

```text
ngrok tunnel available at https://example.ngrok-free.app
```

Check both the local application and the tunnel:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod https://example.ngrok-free.app/health
```

Keep the terminal open. Stopping FastAPI or closing the terminal also stops
the local endpoint used by ngrok.

### 4. Configure the GitHub webhook

For a GitHub App or repository webhook:

1. Open **Settings > Webhooks > Add webhook**.
2. Set **Payload URL** to the ngrok URL followed by `/webhook`, for example
   `https://example.ngrok-free.app/webhook`.
3. Select `application/json` as the content type.
4. Set **Secret** to exactly the same value as `GITHUB_WEBHOOK_SECRET` in `.env`.
5. Subscribe to the **Pull requests** event.
6. Enable the webhook and save the configuration.

A free ngrok URL may change whenever the tunnel restarts. Update the GitHub
payload URL whenever the public URL changes.

### 5. Verify the complete workflow

1. Install the GitHub App on a test repository or configure a token with the
   required permissions.
2. Open, reopen, or update a pull request.
3. In GitHub, open the webhook delivery and verify a `200` response.
4. Confirm in the FastAPI logs that the event was accepted.
5. Verify that the review was published and the execution was saved to the
   configured database.

The webhook must include `X-GitHub-Event`, `X-GitHub-Delivery`, and
`X-Hub-Signature-256`. Invalid signatures are rejected with `401`, previously
registered deliveries are deduplicated, and unsupported actions are ignored.

### ngrok precautions

- The public URL is not an additional authentication mechanism. The webhook
  HMAC-SHA256 secret remains mandatory.
- Limit ngrok usage to test repositories and data.
- Scanners remain isolated in Docker with networking disabled.
- Do not expose tokens or passwords in logs or screenshots.
- For permanent usage, use a stable HTTPS endpoint, reserved domain, managed
  secrets, and automatically renewed tokens.

## Configure GitHub

1. Create a GitHub App (recommended) or a short-lived token reserved for the
   application.
2. Grant at least these repository permissions:
   - **Pull requests**: read and write.
   - **Contents**: read.
   - **Metadata**: read.
3. Subscribe the webhook to **Pull requests**. ReviewOps handles `opened`,
   `reopened`, `synchronize`, and `ready_for_review`. It ignores every other
   action.
4. Set the URL to `https://<your-host>/webhook` and enter the same secret as
   `GITHUB_WEBHOOK_SECRET` in `.env`.
5. Install the application on repositories that require analysis, then open or
   update a pull request to test the flow.

For development, use the detailed ngrok guide above to expose the local
application over HTTPS. For production, use a stable HTTPS endpoint, managed
secrets, and automatically renewed tokens.

## Review workflow

1. GitHub sends `POST /webhook`; ReviewOps validates the signature and
   deduplicates the delivery.
2. The API returns `accepted` and runs the review as a background task.
3. ReviewOps retrieves pull request details, the diff, and a bounded source
   archive limited to 250 MB.
4. Semgrep, Trivy, and CodeQL analyze the content in the configured container.
   If a scanner fails or produces an invalid report, the execution is marked
   as failed; it is never treated as a clean scan.
5. If a scanner finds problems, its findings are published and the LLM call is
   skipped. Otherwise, the LLM produces a structured review.
6. The review is published on GitHub and execution data is stored in the
   configured database.

The scanner container has no network access, does not receive GitHub credentials,
does not access the Docker socket, and mounts the source read-only. It uses a
read-only root filesystem and resource limits. Trivy databases are included in
the image at build time and are considered stale after 14 days. Rebuild the
image if a scan fails because the databases are too old.

## Endpoints

| Method | URL | Purpose |
| --- | --- | --- |
| `GET` | `/` | Basic check; returns the application name. |
| `GET` | `/health` | API availability check. |
| `GET` | `/health/recovery` | Scheduler state, metrics, and dead-letter count. May return `503` if the database is unavailable. |
| `POST` | `/webhook` | Receives GitHub events. |
| `GET` | `/docs` | FastAPI interactive OpenAPI documentation. |

The recovery scheduler discovers a bounded batch of pending or failed findings
and publishes metrics. It does not yet retry scanner executions or automatically
republish comments.

## Tests

```powershell
uv run --group dev pytest
```

The tests use mocked dependencies and do not require a real GitHub token or
LLM API key. Tests that run real scanners require Docker.

## Tested vulnerability classes

Automatic coverage combines Semgrep rules, Trivy analysis, and
security-focused CodeQL analysis.

- **Dynamic code injection**: detects `eval()` and `exec()` that may execute
  code constructed from untrusted input (**CWE-94 / CWE-95**).
- **Command injection**: detects `subprocess` calls with `shell=True` when
  arguments may be interpreted by the shell (**CWE-78**).
- **Unsafe deserialization**: detects `yaml.load()` without a safe loader,
  which could construct arbitrary Python objects (**CWE-502**).
- **Vulnerable dependencies**: Trivy checks installed libraries for known CVEs
  and detected licenses.
- **Misconfiguration**: searches for dangerous configurations in project
  files, containers, and dependencies.
- **Exposed secrets**: searches for API tokens, passwords, and other sensitive
  data left directly in source files.
- **Additional Python vulnerabilities**: CodeQL runs an extended security
  suite covering untrusted data flows, injections, and dangerous APIs.

The vulnerability signatures used to validate the fixtures are defined in
[`scanner/semgrep_rules.yml`](./scanner/semgrep_rules.yml). Synthetic examples
are available in
[`RvpsTest-work/scanner-fixtures/unsafe_patterns.py`](../RvpsTest-work/scanner-fixtures/unsafe_patterns.py).
These examples are intended only for static testing. They must not be imported
or executed with untrusted input.

## Troubleshooting

- **`GITHUB_TOKEN is required` or `LLM_API_KEY is required`**: verify that
  `.env` exists at the repository root and is loaded by the FastAPI process.
- **Webhook signature failure**: the secret configured in GitHub must exactly
  match `GITHUB_WEBHOOK_SECRET`.
- **GitHub cannot reach the webhook**: verify that the URL is public, uses
  HTTPS, and ends with `/webhook`.
- **Docker or image error**: start Docker and rebuild the image using the
  installation command. Adjust `SCANNER_IMAGE` if using another tag.
- **Old Trivy database error**: rebuild the scanner image to download fresh
  databases.
- **PostgreSQL connection error**: verify the URL, network access, and database
  reachability from the application.

## Security and limitations

- Never commit `.env`, production data, tokens, or secrets. Use managed secrets
  for deployments.
- Grant the GitHub token only the required permissions and repositories.
- Files and context sent to the LLM provider are subject to that provider's
  terms and privacy policy. Validate the policy before processing private code.
- Automatic findings can be incomplete or incorrect. Validate conclusions before
  treating them as vulnerabilities.
- Semantic deduplication through Qdrant is standalone and experimental. It is
  not used by the main workflow.
  ## V1's report :
  https://www.linkedin.com/posts/dhiaa-kaouach-077abb201_reviewopsv1-activity-7524970092577599488-56_8?utm_source=share&utm_medium=member_desktop&rcm=ACoAADOZTZsBsVGj-xv1ocM_d9lgupUkFf2iUOA
