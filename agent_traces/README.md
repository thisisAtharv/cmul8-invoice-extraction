# Coding-Agent Traces

Actual exported coding-agent session JSONL from the development of this project (planning, implementation, debugging, dev exploration, Label Studio setup, solution freeze, and held-out test evaluation).

## Files

- [session_01_antigravity.jsonl](session_01_antigravity.jsonl) — `229` valid JSONL records (`353 KB`), preserving step index, source, type, status, timestamps (`created_at`), prompts, responses, and tool calls/results exported from Google Antigravity.

## Secret Scan & Redactions

Automated scan performed prior to committing:
- AWS keys (`AKIA...`): `0` matches
- GitHub tokens (`ghp_...` / `gho_...` / `ghu_...` / `ghs_...` / `ghr_...`): `0` matches
- OpenAI keys (`sk-...`): `0` matches
- Google API keys (`AIza...`): `0` matches
- Bearer tokens: `0` matches
- Private keys (`BEGIN ... PRIVATE KEY`): `0` matches
- Emails: `2` matches — `mingfei.gao@salesforce.com` (public contact email quoted from the INV-CDIP dataset's own `README.md`; kept as public reference).
- **Redacted:** `25` total `<REDACTED_USER>` tokens replacing all local Windows user account references (`Administrator`, including backslash-escaped, forward-slash `C:/Users/...`, and `file:///C:/Users/...` paths); `0` remaining unredacted occurrences.
- Every line (`229/229`) was validated as parseable JSON both before and after redaction.
