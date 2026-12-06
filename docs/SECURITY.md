# Security and Privacy

## Threat model

DataPulse receives **untrusted files** and **untrusted rule text** from users, may hold **personal data** (names, e-mails, phones, national IDs), and can send summaries to an **external LLM**. The main assets are user datasets, the API key, and other workspaces' results.

## Controls

| Area | Control | Where | Tested |
|---|---|---|---|
| File type | Extension whitelist (`.csv`, `.xlsx`) | `security.validate_upload` | ✓ |
| File size | `DATAPULSE_MAX_UPLOAD_MB` (default 200) in code **and** Streamlit `server.maxUploadSize`; row/column caps after parsing | `security`, `ingestion`, `.streamlit/config.toml` | ✓ |
| Disguised files | XLSX must start with the ZIP magic bytes and contain `[Content_Types].xml`; CSV with NUL bytes is rejected as binary | `security` | ✓ |
| Zip bomb | Sum of uncompressed sizes checked before openpyxl opens the workbook (`DATAPULSE_MAX_XLSX_UNCOMPRESSED_MB`) | `security` | ✓ |
| File system | Uploads are processed in memory and never written under a user-supplied name; `safe_filename` strips directories, hidden-file dots and unsafe characters | `security.safe_filename` | ✓ |
| Code execution via rules | Rule expressions are parsed with `ast` and checked against a whitelist of nodes and functions; no `eval`/`exec`; YAML via `yaml.safe_load`; 500-character limit; unknown YAML keys rejected | `expressions.py`, `rules.py` | ✓ |
| CSV/formula injection (CWE-1236) | Cells starting with `=`/`@`, or with `+ - \t \r` followed by callable text, get a `'` prefix in every CSV/Excel export | `security.neutralize_formulas`, reports, downloads | ✓ |
| Secrets | `ANTHROPIC_API_KEY` read only from the environment by the SDK; never stored, displayed or logged; `.env` is git-ignored; `.env.example` holds no values | `config.py`, `assistant.py` | ✓ (redaction) |
| Logs | A `RedactingFilter` removes API keys, `api_key=` pairs and e-mail addresses from every record; errors are logged by exception *type*, not content; rotating files under `storage/logs` | `logging_setup.py` | ✓ |
| Error disclosure | Users see friendly messages; stack traces are hidden (`client.showErrorDetails = false`) | `.streamlit/config.toml` | — |
| LLM data minimisation | The prompt contains aggregates (scores, counts, column summaries). Examples for e-mail, phone, person-name and national-ID columns are masked; raw rows are never sent. A test asserts no raw e-mail appears in the context | `assistant.build_context`, `checks.base.mask_value` | ✓ |
| LLM output | Numbers in answers are checked against the context, and unverifiable ones are shown as a warning; refusals and API errors fall back to the deterministic assistant | `assistant.py` | ✓ (mocked) |
| Session isolation | Each browser session gets a random 48-bit workspace id; every repository function filters on `workspace_id`; the shared demo workspace contains only synthetic data | `ui/state.py`, `storage/repository.py` | ✓ |
| Data at rest | Only metadata, statistics and masked examples are stored, not the dataset | `storage/models.py` | — |
| CSRF | Streamlit XSRF protection enabled | `.streamlit/config.toml` | — |

## Residual risks and production recommendations

1. **No authentication.** A workspace id lives in the browser session, so anyone who can reach the app can create their own workspace. For production, put the app behind SSO (an OAuth2 proxy or the platform's identity provider) and derive the workspace from the user or team identity.
2. **Shared demo workspace.** Users who select it share sample history by design. Disable it in production.
3. **PII in reports.** The PDF/Excel reports include masked examples only, but the cleaned data downloads contain the full dataset. That is intended, so access control on the app is required.
4. **SQLite file permissions.** Restrict `storage/` to the service user, or use PostgreSQL with TLS and least-privilege credentials.
5. **Dependency updates.** Pin versions with a lock file in production and run `pip-audit` in CI.
6. **Data residency.** With the LLM enabled, aggregate results leave the environment. Document this in the privacy notice, or set `DATAPULSE_DISABLE_LLM=1`.
