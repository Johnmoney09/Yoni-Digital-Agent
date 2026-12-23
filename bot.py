import html
import json
import os
import re
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["TELEGRAM_CHANNEL_ID"]
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
UNSPLASH_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
FALLBACK_PHOTO = "PHOTO_PATH.png"
TEMP_PHOTO = "post_image.jpg"

TOPICS = [
    (
        "Business & Growth",
        "business models, startups, market trends, monetization, or founder insights (NOT an AI tool)",
        (
            "💡 [Main insight]\n\n"
            "📊 Why It Matters: [Market or founder impact]\n\n"
            "🎯 Action Idea: [One concrete thing to apply]"
        ),
        "business strategy office",
    ),
    (
        "Digital Skills",
        "practical career, freelance, design, coding, marketing skills or free courses (NOT an AI tool)",
        (
            "👉 [Free access note; remind readers to verify current limits]\n\n"
            "👌 How to Use: [1-2 short steps]\n\n"
            "👌 Example: [Short practical use case]"
        ),
        "online learning laptop",
    ),
    (
        "Tech & Hardware",
        "consumer tech, developer tools, cybersecurity, cloud, gadgets, or engineering updates (NOT an AI tool)",
        (
            "⚡ What Changed: [Core update]\n\n"
            "🔍 Who Should Care: [Target audience]\n\n"
            "🛠️ Practical Angle: [Real-world implication]"
        ),
        "modern hardware engineering",
    ),
    (
        "AI Workflows",
        "one trending AI tool, agent, or practical automation workflow",
        (
            "👉 [Free access note; remind readers to verify current limits]\n\n"
            "👌 How to Use: [1-2 short steps]\n\n"
            "👌 Example: [Short prompt or workflow]"
        ),
        "artificial intelligence workspace",
    ),
    (
        "Impact Stories",
        (
            "a real, historically verified person from ANY field—tech founders, business leaders, "
            "scientists, inventors, athletes, or creatives (such as Steve Jobs, Elon Musk, Jeff Bezos, "
            "Marie Curie, Nikola Tesla, or Abebe Bikila)—who overcame a major setback or changed the world. "
            "Avoid repeating the same person or sticking only to sports."
        ),
        (
            "🌟 [Concise, vivid 2-3 sentence account of the turning point, failure, or breakthrough]\n\n"
            "💡 [Core takeaway on discipline, vision, innovation, or resilience]\n\n"
            "✅ [One 15-20 minute practical action the reader can take today]"
        ),
        "inspiring leader portrait workspace",
    ),
]


def get_available_models() -> list[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    try:
        resp = requests.get(url, timeout=20)
        resp.raise_for_status()
        models = resp.json().get("models", [])
        names = []
        for m in models:
            methods = m.get("supportedGenerationMethods", [])
            name = m.get("name", "").replace("models/", "")
            if "generateContent" in methods and "gemini" in name:
                names.append(name)
        names.sort(key=lambda x: (0 if "flash" in x else 1, x))
        print("Available models:", names[:10])
        return names
    except Exception as exc:
        print("ListModels failed:", exc)
        return []


def _call_gemini(model: str, prompt: str, use_search: bool) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    if use_search:
        payload["tools"] = [{"google_search": {}}]

    resp = requests.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _normalize_hashtags(caption: str) -> str:
    tags = re.findall(r"#[A-Za-z0-9_]+", caption)
    clean_tags = []
    seen = set()
    for t in tags:
        key = t.lower()
        if key not in seen:
            seen.add(key)
            clean_tags.append(t)

    for default_tag in ("#DigitalTrends", "#TrendingNow"):
        if len(clean_tags) < 3 and default_tag.lower() not in seen:
            seen.add(default_tag.lower())
            clean_tags.append(default_tag)

    clean_tags = clean_tags[:4]
    body = re.sub(r"(?:\n?\s*#[A-Za-z0-9_]+)+\s*$", "", caption).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    tag_line = " ".join(clean_tags)
    combined = f"{body}\n\n{tag_line}" if tag_line else body
    return combined[:1000]


def _format_html_caption(text: str) -> str:
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)
    cleaned = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", cleaned)

    placeholders: list[tuple[str, str]] = []

    def _keep_tag(match: re.Match) -> str:
        token = f"@@TGHTML{len(placeholders)}@@"
        placeholders.append((token, match.group(0)))
        return token

    protected = re.sub(
        r"(?i)</?b>|(?i)<a\s+href=[\"']https?://[^\"']+[\"']>[^<]+</a>|(?i)</a>",
        _keep_tag,
        cleaned,
    )

    escaped = html.escape(protected, quote=False)
    for token, original in placeholders:
        escaped = escaped.replace(token, original)

    escaped = re.sub(r"\n{3,}", "\n\n", escaped)
    return escaped[:1024]


def fetch_trending_post(run_index: int = 0) -> tuple[str, str]:
    category_name, category_rule, category_format, default_query = TOPICS[run_index % len(TOPICS)]

    prompt = (
        f"Use Google Search to find ONE current, trending, or verified item for category: {category_name}. "
        f"Focus strictly on: {category_rule}.\n"
        "Write a Telegram channel post in English using this exact structure with ONE blank line between "
        "every section (under 820 characters):\n"
        "📌 <b>[Short, punchy title]</b>\n\n"
        f"{category_format}\n\n"
        "  Join : @YoNiDigital1\n\n"
        "#TopicTag1 #TopicTag2 #TrendingTag1 #TrendingTag2\n\n"
        "Formatting rules:\n"
        "- Use Telegram HTML ONLY: bold titles with <b>...</b> and links with <a href=\"URL\">Label</a>.\n"
        "- NEVER use ** or raw Markdown asterisks, and do not keep literal [brackets].\n"
        "- Leave a blank line between every emoji-headed block.\n"
        "Hashtag rules:\n"
        "- First TWO hashtags MUST directly match this post's topic (CamelCase, no spaces).\n"
        "- Next ONE or TWO hashtags MUST be current/trending tags relevant right now.\n"
        "After the hashtags, output on a new line ONLY:\n"
        "IMAGE_QUERY: [2-4 English keywords for an Unsplash photo matching the topic]"
    )

    raw_text = None
    last_error = None

    models_to_try = get_available_models()
    if not models_to_try:
        models_to_try = ["gemini-flash-latest", "gemini-2.5-flash"]

    for model in models_to_try:
        for use_search in (True, False):
            try:
                raw_text = _call_gemini(model, prompt, use_search)
                print(f"Gemini succeeded with model={model}, search={use_search} | category={category_name}")
                break
            except Exception as exc:
                last_error = exc
                print(f"Gemini failed ({model}, search={use_search}): {exc}")
        if raw_text:
            break

    if not raw_text:
        raise RuntimeError(f"All Gemini attempts failed: {last_error}")

    query_match = re.search(r"IMAGE_QUERY:\s*(.+)", raw_text)
    image_query = query_match.group(1).strip() if query_match else default_query

    caption = re.sub(r"\n?IMAGE_QUERY:.*", "", raw_text, flags=re.S).strip()
    caption = _normalize_hashtags(caption)
    caption = _format_html_caption(caption)
    return caption, image_query


def download_unsplash_photo(query: str) -> str:
    if not UNSPLASH_KEY:
        return FALLBACK_PHOTO

    try:
        resp = requests.get(
            "https://api.unsplash.com/photos/random",
            params={"query": query, "orientation": "landscape"},
            headers={"Authorization": f"Client-ID {UNSPLASH_KEY}"},
            timeout=20,
        )
        resp.raise_for_status()
        img_url = resp.json()["urls"]["regular"]

        img_resp = requests.get(img_url, timeout=30)
        img_resp.raise_for_status()
        with open(TEMP_PHOTO, "wb") as f:
            f.write(img_resp.content)
        return TEMP_PHOTO
    except Exception as exc:
        print("Unsplash fallback to logo:", exc)
        return FALLBACK_PHOTO


def send_draft_for_approval(caption: str, photo_path: str) -> None:
    if not ADMIN_CHAT_ID:
        raise ValueError("ADMIN_CHAT_ID is required for draft approval mode.")
    if not os.path.exists(photo_path):
        raise FileNotFoundError(f"Photo not found: {photo_path}")

    safe_caption = _format_html_caption(f"📝 DRAFT (not posted yet)\n\n{caption}")
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Approve & Post", "callback_data": "approve_post"},
                {"text": "❌ Reject", "callback_data": "reject_post"},
            ]
        ]
    }

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    with open(photo_path, "rb") as img:
        resp = requests.post(
            url,
            data={
                "chat_id": ADMIN_CHAT_ID,
                "caption": safe_caption,
                "parse_mode": "HTML",
                "reply_markup": json.dumps(reply_markup),
            },
            files={"photo": img},
            timeout=30,
        )
    print("Draft sent:", resp.status_code, resp.text)
    resp.raise_for_status()


def post_to_channel(caption: str, photo_path: str) -> None:
    if not os.path.exists(photo_path):
        raise FileNotFoundError(f"Photo not found: {photo_path}")

    safe_caption = _format_html_caption(caption)
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    with open(photo_path, "rb") as img:
        resp = requests.post(
            url,
            data={
                "chat_id": CHANNEL_ID,
                "caption": safe_caption,
                "parse_mode": "HTML",
            },
            files={"photo": img},
            timeout=30,
        )
    print(resp.status_code, resp.text)
    resp.raise_for_status()


if __name__ == "__main__":
    run_number = int(os.getenv("GITHUB_RUN_NUMBER", "0"))
    caption, query = fetch_trending_post(run_index=run_number)
    photo_path = download_unsplash_photo(query)
    try:
        if ADMIN_CHAT_ID:
            send_draft_for_approval(caption, photo_path)
        else:
            post_to_channel(caption, photo_path)
    finally:
        if photo_path == TEMP_PHOTO and os.path.exists(TEMP_PHOTO):
            os.remove(TEMP_PHOTO)
