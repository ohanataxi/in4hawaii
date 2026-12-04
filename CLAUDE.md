# CLAUDE.md

Automated daily Instagram posting for a hair salon in Hawaii (topics: Haircut, Hair Color, Perm, Hair Treatment).

## Layout
- `scripts/post_instagram.py` — the whole pipeline: picks topic/keyword/CTA/media, writes the caption with the Claude API, publishes via the Instagram Graph API, appends to `state/history.json`.
- Two steps: `prepare` (pick, caption, watermark photo into `posted/`, write `state/pending.json`) → workflow commits+pushes so the photo has a public URL → `publish` (posts at that commit's raw URL, appends history, deletes pending).
- `assets/logo.png` — watermark stamped bottom-right on photos (videos, and images with `branded` in the name, are posted unchanged).
- Media file names starting with a topic keyword slug (e.g. `bob-haircut-01.jpg`) force that keyword. An empty topic folder falls back to the next topic with media.
- `config/salon.json` — salon details, per-topic keyword lists, CTAs, hashtags. Content changes go here, not in code.
- `media/<topic>/` — photos (.jpg/.jpeg only) and videos (.mp4/.mov → Reels). Served to Instagram from raw.githubusercontent.com, so the repo must stay public.
- `state/history.json` — post log; drives rotation. Committed by the workflow. Don't hand-edit unless asked.
- `.github/workflows/daily-instagram.yml` — daily cron (19:23 UTC = 9:23 AM HST) plus manual run with a dry-run toggle.

## Commands
```bash
pip install -r requirements.txt
python scripts/post_instagram.py --dry-run              # preview, publishes nothing
python scripts/post_instagram.py --dry-run --topic perm # force a topic; writes watermarked preview to posted/ (don't commit it)
python -m py_compile scripts/post_instagram.py          # quick syntax check (no test suite yet)
```
Never run without `--dry-run` from a dev session: it publishes a real post.

## Conventions
- Python 3.12+, single script, dependencies limited to `anthropic`, `requests` and `pillow`.
- Claude model `claude-opus-5-5`, structured JSON output (hook + body), body 85–115 words, effort `low`.
- Instagram Graph API version is the `GRAPH_API` constant; container → poll `status_code` → `media_publish`.
- Secrets (`ANTHROPIC_API_KEY`, `IG_USER_ID`, `IG_ACCESS_TOKEN`) live only in GitHub Actions secrets. Never commit them.
- Times are Hawaii time (`Pacific/Honolulu`, no DST).
- Commit to a feature branch and push; open a PR only when asked.
