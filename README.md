# Daily Instagram posts for the salon

A GitHub Actions job posts to Instagram once a day at **9:23 AM Hawaii time**. Each post has:

| Part | Where it comes from |
|---|---|
| **Topic** | Rotates daily: Haircut → Hair Color → Perm → Hair Treatment |
| **Keyword** | Next keyword in that topic's list in `config/salon.json` |
| **~100 words** | Written fresh by Claude around the keyword, with one useful tip |
| **Image or video** | Next unused file in `media/haircut/`, `media/haircolor/`, `media/perm/` or `media/treatment/` |
| **CTA** | Rotates through the `ctas` list in `config/salon.json`, plus hashtags |
| **Logo** | `assets/logo.png` is stamped in the bottom-right corner of every photo (your originals are left untouched; the stamped copy is saved in `posted/`). Images with `branded` in the file name already have the logo and are posted as-is. |

## One-time setup

### 1. Fill in your salon details
Edit `config/salon.json`: salon name, booking link, phone, Instagram handle, keywords, CTAs and hashtags. The job won't publish while `YOUR SALON NAME` or other placeholders remain.

### 2. Add photos and videos
Put files in the matching folder:

- `media/haircut/`
- `media/haircolor/`
- `media/perm/`
- `media/treatment/`

Photos must be **.jpg / .jpeg** (Instagram's API rejects PNG/HEIC). Videos must be **.mp4 / .mov** and are posted as Reels (3–90 seconds, vertical 9:16 works best). **Tip:** start a file name with one of the topic's keywords (e.g. `bob-haircut-01.jpg`, `balayage-02.jpg`) and that day's caption will use that keyword, so the words match the picture. Each file is reused only after every other file in its folder has been posted. Aim for at least 10 per folder.

> This repository is public, and Instagram downloads the media from its public GitHub link. Only add photos you have the client's permission to share.

### 3. Connect Instagram
You need an Instagram **Business or Creator** account linked to a Facebook Page.

1. Go to [developers.facebook.com](https://developers.facebook.com), create an app (type **Business**), and add the **Instagram** product.
2. Grant the permissions `instagram_basic`, `instagram_content_publish` and `pages_show_list`.
3. Generate a **long-lived access token** (60 days, refreshable) or a System User token from Meta Business Settings (doesn't expire).
4. Find your Instagram account ID. In the Graph API Explorer, run `me/accounts?fields=instagram_business_account` and copy the `instagram_business_account.id`.

### 4. Get a Claude API key
Create one at [platform.claude.com](https://platform.claude.com) → API keys.

### 5. Add the secrets to GitHub
In the repository, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Value |
|---|---|
| `ANTHROPIC_API_KEY` | Your Claude API key |
| `IG_USER_ID` | Your Instagram business account ID |
| `IG_ACCESS_TOKEN` | Your long-lived access token |

### 6. Test it
Go to **Actions → Daily Instagram post → Run workflow**. Keep **Preview only** ticked and check the log for the caption. Untick it to publish a real post. After that, it runs by itself every day.

## Day-to-day

- **Change the logo:** replace `assets/logo.png` (a PNG with a transparent background, at least 400 px wide, looks sharpest). Size, margin and opacity are the `LOGO_*` settings near the top of `scripts/post_instagram.py`.

- **Change the time:** edit the `cron` line in `.github/workflows/daily-instagram.yml` (it's in UTC; Hawaii is UTC−10).
- **Pause posting:** Actions → Daily Instagram post → ⋯ → Disable workflow.
- **See what was posted:** `state/history.json`, which the job updates after each post.
- **Token expired?** Generate a new one and update the `IG_ACCESS_TOKEN` secret.

## Running locally

```bash
pip install -r requirements.txt
python scripts/post_instagram.py --dry-run
```

Without `ANTHROPIC_API_KEY`, the dry run uses a placeholder caption.
