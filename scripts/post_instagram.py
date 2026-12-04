#!/usr/bin/env python3
"""Daily Instagram post for the hair salon.

Each run builds one post:
  * topic     - rotates Haircut -> Hair Color -> Perm -> Hair Treatment by day
  * keyword   - rotates through that topic's keyword list (config/salon.json)
  * caption   - ~100 words written by Claude around the keyword
  * media     - next unused image/video from media/<topic>/
  * CTA       - rotates through config ctas
then publishes it with the Instagram Graph API.

Photos get the salon logo (assets/logo.png) stamped in the bottom-right
corner; the watermarked copy is saved to posted/ and the original is untouched.

Usage:
  python scripts/post_instagram.py --dry-run          # preview only, publish nothing
  python scripts/post_instagram.py prepare            # build post -> state/pending.json
  python scripts/post_instagram.py publish            # publish state/pending.json
  python scripts/post_instagram.py prepare --topic perm   # force a topic

In GitHub Actions, the workflow runs `prepare`, pushes the watermarked photo so
it has a public URL, then runs `publish`.

Environment variables (set as GitHub Actions secrets):
  ANTHROPIC_API_KEY      - Claude API key, for writing captions
  IG_USER_ID             - Instagram Business/Creator account ID
  IG_ACCESS_TOKEN        - long-lived Instagram Graph API token
  MEDIA_BASE_URL         - public URL where media/ is served (set automatically
                           in GitHub Actions to the repo's raw.githubusercontent URL)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "salon.json"
HISTORY_PATH = ROOT / "state" / "history.json"
PENDING_PATH = ROOT / "state" / "pending.json"
MEDIA_DIR = ROOT / "media"
POSTED_DIR = ROOT / "posted"
LOGO_PATH = ROOT / "assets" / "logo.png"

GRAPH_API = "https://graph.facebook.com/v23.0"
CLAUDE_MODEL = "claude-opus-5-5"
TOPIC_ORDER = ["haircut", "haircolor", "perm", "treatment"]
IMAGE_EXT = {".jpg", ".jpeg"}  # Instagram API only accepts JPEG images
VIDEO_EXT = {".mp4", ".mov"}
TARGET_WORDS = 100
WORD_RANGE = (85, 115)


# ---------------------------------------------------------------- config/state

def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text())


def load_history() -> list[dict]:
    if HISTORY_PATH.exists():
        return json.loads(HISTORY_PATH.read_text())
    return []


def save_history(history: list[dict]) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n")


def check_placeholders(config: dict) -> list[str]:
    problems = []
    for key in ("salon_name", "booking_link", "phone", "instagram_handle"):
        if "YOUR" in str(config.get(key, "")).upper() or "000-0000" in str(config.get(key, "")):
            problems.append(f"config/salon.json: '{key}' is still a placeholder")
    return problems


# ---------------------------------------------------------------- choosing

def pick_topic(today: dt.date, forced: str | None) -> str:
    if forced:
        return forced
    return TOPIC_ORDER[today.toordinal() % len(TOPIC_ORDER)]


def count_for(history: list[dict], topic: str) -> int:
    return sum(1 for h in history if h.get("topic") == topic)


def pick_keyword(config: dict, topic: str, history: list[dict]) -> str:
    keywords = config["topics"][topic]["keywords"]
    return keywords[count_for(history, topic) % len(keywords)]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("'", "").replace("’", "")).strip("-")


def keyword_from_filename(config: dict, topic: str, media: Path | None) -> str | None:
    """A photo named e.g. 'bob-haircut-01.jpg' gets the keyword 'bob haircut'."""
    if media is None:
        return None
    name = slug(media.stem)
    matches = [k for k in config["topics"][topic]["keywords"] if slug(k) in name]
    return max(matches, key=len) if matches else None


def pick_cta(config: dict, history: list[dict]) -> str:
    ctas = config["ctas"]
    return ctas[len(history) % len(ctas)].format(phone=config.get("phone", ""))


def list_media(topic: str) -> list[Path]:
    folder = MEDIA_DIR / topic
    if not folder.is_dir():
        return []
    return sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXT | VIDEO_EXT
    )


def pick_media(topic: str, history: list[dict]) -> Path | None:
    """Least-recently-used file in media/<topic>/ (never-used files first)."""
    files = list_media(topic)
    if not files:
        return None
    last_used: dict[str, int] = {}
    for i, h in enumerate(history):
        if h.get("media"):
            last_used[h["media"]] = i
    return min(files, key=lambda p: (last_used.get(rel(p), -1), p.name))


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- caption

CAPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string"},
        "body": {"type": "string"},
    },
    "required": ["hook", "body"],
    "additionalProperties": False,
}


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'’-]+\b", text))


def generate_caption_claude(config: dict, topic: str, keyword: str, recent_hooks: list[str]) -> dict:
    import anthropic

    client = anthropic.Anthropic()
    label = config["topics"][topic]["label"]
    system = (
        f"You write Instagram captions for {config['salon_name']}, a hair salon in "
        f"{config['location']}. Brand voice: {config['brand_voice']} "
        f"Write in {config['language']}."
    )
    prompt = (
        f"Write today's Instagram post about {label}, built around the keyword "
        f"\"{keyword}\".\n\n"
        f"- hook: one short attention-grabbing first line (max 12 words, may use 1 emoji).\n"
        f"- body: about {TARGET_WORDS} words ({WORD_RANGE[0]}-{WORD_RANGE[1]}). Use the exact "
        f"keyword \"{keyword}\" naturally at least once. Give one genuinely useful tip or "
        f"insight a client would value. Plain sentences, at most 2 emojis, no hashtags, "
        f"no call to action (one is added separately), no prices or promises you can't verify.\n"
    )
    if recent_hooks:
        prompt += "\nDon't repeat these recent opening lines:\n" + "\n".join(f"- {h}" for h in recent_hooks)

    for _ in range(3):
        response = client.beta.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": CAPTION_SCHEMA},
            },
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("Claude declined to write this caption")
        text = next(b.text for b in response.content if b.type == "text")
        data = json.loads(text)
        n = word_count(data["body"])
        if WORD_RANGE[0] <= n <= WORD_RANGE[1]:
            return data
        prompt += f"\n\n(Your last body was {n} words. It must be {WORD_RANGE[0]}-{WORD_RANGE[1]} words.)"
    return data  # close enough after 3 tries


def generate_caption_template(config: dict, topic: str, keyword: str) -> dict:
    """Offline fallback used only for --dry-run without an API key."""
    label = config["topics"][topic]["label"]
    return {
        "hook": f"✨ Thinking about a {keyword}?",
        "body": (
            f"[TEMPLATE PREVIEW - set ANTHROPIC_API_KEY for real captions] "
            f"Our stylists at {config['salon_name']} love helping you find the right {label.lower()} "
            f"for your hair type, face shape and lifestyle. A {keyword} can refresh your whole look."
        ),
    }


def build_caption(config: dict, hook: str, body: str, keyword: str, cta: str) -> str:
    tags = list(config.get("hashtags", []))
    kw_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", keyword.title())
    if kw_tag.lower() not in {t.lower() for t in tags}:
        tags.insert(0, kw_tag)
    return f"{hook}\n\n{body}\n\n👉 {cta}\n\n{' '.join(tags[:30])}"


# ---------------------------------------------------------------- watermark

LOGO_SCALE = 0.16    # logo width as a share of the photo's shorter side
LOGO_MARGIN = 0.035  # gap from the edges as a share of the shorter side
LOGO_OPACITY = 0.92


def watermark(src: Path, dest: Path) -> Path:
    """Save a copy of `src` with the logo in the bottom-right corner."""
    from PIL import Image, ImageOps

    photo = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    logo = Image.open(LOGO_PATH).convert("RGBA")
    short = min(photo.size)
    size = max(48, int(short * LOGO_SCALE))
    logo = logo.resize((size, int(logo.height * size / logo.width)), Image.LANCZOS)
    if LOGO_OPACITY < 1:
        alpha = logo.getchannel("A").point(lambda a: int(a * LOGO_OPACITY))
        logo.putalpha(alpha)
    margin = int(short * LOGO_MARGIN)
    pos = (photo.width - logo.width - margin, photo.height - logo.height - margin)
    photo.paste(logo, pos, logo)
    dest.parent.mkdir(parents=True, exist_ok=True)
    photo.save(dest, "JPEG", quality=92)
    return dest


# ---------------------------------------------------------------- Instagram

def media_url(path: Path) -> str:
    base = os.environ.get("MEDIA_BASE_URL", "").rstrip("/")
    if not base:
        raise RuntimeError("MEDIA_BASE_URL is not set (public URL where the repo's files are served)")
    return f"{base}/{quote(rel(path))}"


def graph(method: str, path: str, **params) -> dict:
    params["access_token"] = os.environ["IG_ACCESS_TOKEN"]
    r = requests.request(method, f"{GRAPH_API}/{path}", data=params if method == "POST" else None,
                         params=params if method == "GET" else None, timeout=60)
    data = r.json()
    if r.status_code >= 400 or "error" in data:
        raise RuntimeError(f"Instagram API error on {path}: {data.get('error', data)}")
    return data


def publish(path: Path, caption: str) -> str:
    ig_user = os.environ["IG_USER_ID"]
    url = media_url(path)
    if path.suffix.lower() in VIDEO_EXT:
        container = graph("POST", f"{ig_user}/media", media_type="REELS", video_url=url,
                          caption=caption, share_to_feed="true")
    else:
        container = graph("POST", f"{ig_user}/media", image_url=url, caption=caption)
    cid = container["id"]

    # Wait for Instagram to finish fetching/processing the media (videos take a while).
    for _ in range(60):
        status = graph("GET", cid, fields="status_code,status").get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram could not process {url}: {status}")
        time.sleep(10)
    else:
        raise RuntimeError("Timed out waiting for Instagram to process the media")

    return graph("POST", f"{ig_user}/media_publish", creation_id=cid)["id"]


# ---------------------------------------------------------------- main

def prepare(args, config: dict, history: list[dict], today: dt.date) -> dict | None:
    topic = pick_topic(today, args.topic)
    if not args.topic and not list_media(topic):
        # Today's topic has no photos yet: use the next topic that does.
        start = TOPIC_ORDER.index(topic)
        for t in TOPIC_ORDER[start:] + TOPIC_ORDER[:start]:
            if list_media(t):
                print(f"No media in media/{topic}/; using {t} instead.")
                topic = t
                break
    media = pick_media(topic, history)
    keyword = keyword_from_filename(config, topic, media) or pick_keyword(config, topic, history)
    cta = pick_cta(config, history)

    if media is None:
        print(f"No JPEG/MP4/MOV files in media/{topic}/. Add some and try again.", file=sys.stderr)
        if not args.dry_run:
            return None

    post_media = media
    # Files with "branded" in the name already carry the logo: don't stamp them twice.
    if (media is not None and media.suffix.lower() in IMAGE_EXT and LOGO_PATH.exists()
            and "branded" not in media.stem.lower()):
        post_media = watermark(media, POSTED_DIR / f"{today.isoformat()}-{media.stem}.jpg")

    recent_hooks = [h["hook"] for h in history[-10:] if h.get("hook")]
    if os.environ.get("ANTHROPIC_API_KEY"):
        cap = generate_caption_claude(config, topic, keyword, recent_hooks)
    else:
        cap = generate_caption_template(config, topic, keyword)
    caption = build_caption(config, cap["hook"], cap["body"], keyword, cta)

    print("=" * 60)
    print(f"Date:    {today}")
    print(f"Topic:   {config['topics'][topic]['label']}")
    print(f"Keyword: {keyword}")
    print(f"Media:   {rel(media) if media else '(none)'}")
    if post_media is not None and post_media != media:
        print(f"Posted:  {rel(post_media)} (with logo)")
    print(f"Words:   {word_count(cap['body'])} (body)")
    print("-" * 60)
    print(caption)
    print("=" * 60)

    return {
        "date": today.isoformat(),
        "topic": topic,
        "keyword": keyword,
        "media": rel(media) if media else None,
        "post_media": rel(post_media) if post_media else None,
        "hook": cap["hook"],
        "cta": cta,
        "caption": caption,
    }


def preflight(config: dict, history: list[dict], today: dt.date) -> int | None:
    problems = check_placeholders(config)
    missing = [v for v in ("ANTHROPIC_API_KEY", "IG_USER_ID", "IG_ACCESS_TOKEN") if not os.environ.get(v)]
    problems += [f"environment variable {v} is not set" for v in missing]
    if any(h.get("date") == today.isoformat() and h.get("post_id") for h in history):
        print(f"Already posted today ({today}); skipping.")
        return 0
    if problems:
        print("Cannot publish:\n  - " + "\n  - ".join(problems), file=sys.stderr)
        return 1
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", nargs="?", choices=["prepare", "publish"],
                    help="prepare: build the post; publish: post state/pending.json")
    ap.add_argument("--dry-run", action="store_true", help="build and print the post, publish nothing")
    ap.add_argument("--topic", choices=TOPIC_ORDER, help="force a topic instead of the daily rotation")
    args = ap.parse_args()

    config = load_config()
    history = load_history()
    today = dt.date.today()

    if args.dry_run:
        prepare(args, config, history, today)
        print("Dry run: nothing was published.")
        return 0

    if args.step == "prepare":
        stop = preflight(config, history, today)
        if stop is not None:
            return stop
        post = prepare(args, config, history, today)
        if post is None:
            return 1
        PENDING_PATH.write_text(json.dumps(post, indent=2, ensure_ascii=False) + "\n")
        print(f"Saved {rel(PENDING_PATH)}; run 'publish' once {post['post_media']} is online.")
        return 0

    if args.step == "publish":
        if not PENDING_PATH.exists():
            print("Nothing to publish (state/pending.json not found).")
            return 0
        if not os.environ.get("MEDIA_BASE_URL"):
            print("MEDIA_BASE_URL is not set.", file=sys.stderr)
            return 1
        post = json.loads(PENDING_PATH.read_text())
        post_id = publish(ROOT / post["post_media"], post["caption"])
        print(f"Published! Instagram media id: {post_id}")
        post.pop("caption")
        post["post_id"] = post_id
        history.append(post)
        save_history(history)
        PENDING_PATH.unlink()
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
