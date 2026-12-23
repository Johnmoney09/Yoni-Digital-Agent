import html
import json
import os
import re
import requests

BOT_TOKEN = os.getenv("JOB_BOT_TOKEN") or os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["JOB_CHANNEL_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
UNSPLASH_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
FALLBACK_PHOTO = "PHOTO_PATH.png"
TEMP_PHOTO = "job_post_image.jpg"
HISTORY_FILE = "job_history.json"

TOPICS = [
    (
        "Ethiopia Jobs & Vacancies",
        (
            "verified current job vacancies in Ethiopia from Ethiopian job portals, "
            "banks, NGOs, or official company career pages via Google Search. "
            "Include role, organization, location, and application link if verified."
        ),
        (
            "🏢 ድርጅት & ቦታ: [Organization + City/Remote]\n\n"
            "📋 መስፈርት: [Key qualification, experience, or deadline if verified]\n\n"
            "🔗 ማመልከቻ: [Verified <a href=\"URL\">Apply Link</a> or source name]"
        ),
        "modern office hiring team",
    ),
    (
        "Remote & Global Jobs",
        (
            "verified remote, international, or entry-to-mid-level career openings "
            "from official company vacancy pages or reputable boards via Google Search."
        ),
        (
            "🌍 ዓይነት: [Remote / Hybrid / Contract + Role]\n\n"
            "🛠️ ዋና ክህሎት: [Core skills required]\n\n"
            "🔗 ማመልከቻ: [Verified <a href=\"URL\">Career Page</a> or source name]"
        ),
        "remote developer laptop workspace",
    ),
    (
        "Scholarships & Fellowships",
        (
            "verified active or upcoming scholarships, grants, or fellowships "
            "(undergraduate, master's, PhD, or short programs) via Google Search. "
            "Never guess deadlines or funding amounts."
        ),
        (
            "🎓 ደረጃ & ሀገር: [Degree/program + country or online]\n\n"
            "💰 ድጋፍ & ቀነ-ገደብ: [Funding note + verified deadline if available]\n\n"
            "🔗 ዝርዝር: [Verified <a href=\"URL\">Official Link</a>]"
        ),
        "university library graduation",
    ),
    (
        "Internships & Entry Programs",
        (
            "verified graduate trainee programs, internships, or bootcamps "
            "for students and early-career professionals via Google Search."
        ),
        (
            "🚀 ፕሮግራም: [Company/institution + track]\n\n"
            "📌 ለማን ይሆናል: [Target background]\n\n"
            "🔗 ማመልከቻ: [Verified <a href=\"URL\">Apply Link</a>]"
        ),
        "young professionals coworking",
    ),
]


def load_recent_history(limit: int = 15) -> list[str]:
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data[-limit:] if isinstance(data, list) else []
    except Exception:
        return []


def save_to_history(caption: str, limit: int = 40) -> None:
    first_line = caption.splitlines()[0].strip() if caption.splitlines() else ""
    clean_title = re.sub(r"<[^>]+>", "", first_line).strip()
    if not clean_title:
        return
    history = load_recent_history(limit=limit)
    if clean_title not in history[-5:]:
        history.append(clean_title)
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history[-limit:], f, ensure_ascii=False, indent=2)


def get_available_models() -> list[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
    try:
        resp = requests.get(url, timeout=20)
        resp.raise_for_status()
        models = resp.json().get("models", [])
        names = []
        blocked = ("image", "audio", "tts", "veo", "embedding")
        for m in models:
            methods = m.get("supportedGenerationMethods", [])
            name = m.get("name", "").replace("models/", "")
            if "generateContent" in methods and "gemini" in name:
                if not any(b in name.lower() for b in blocked):
                    names.append(name)
        names.sort(key=lambda x: (0 if "flash" in x else 1, x))
        return names
    except Exception as exc:
        print("ListModels failed:", exc)
        return []


def _call_gemini(model: str, prompt: str, use_search: bool) -> str:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.65},
    }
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

    for default_tag in ("#EthiopiaJobs", "#Scholarships2026", "#CareerBoost"):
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

    allowed_pattern = re.compile(
        r"</?b>|<a\s+href=[\"']https?://[^\"']+[\"']>[^<]+</a>|</a>",
        re.IGNORECASE,
    )
    protected = allowed_pattern.sub(_keep_tag, cleaned)

    escaped = html.escape(protected, quote=False)
    for token, original in placeholders:
        escaped = escaped.replace(token, original)

    escaped = re.sub(r"\n{3,}", "\n\n", escaped)
    return escaped[:1024]


def fetch_job_post(run_index: int = 0) -> tuple[str, str]:
    category_name, category_rule, category_format, default_query = TOPICS[run_index % len(TOPICS)]
    recent_history = load_recent_history()
    history_clause = (
        f"\nDo NOT repeat any of these recent listings: {', '.join(recent_history)}."
        if recent_history
        else ""
    )

    prompt = (
        f"Use Google Search to find ONE real, verified item for category: {category_name}. "
        f"Focus strictly on: {category_rule}.\n"
        "Write a Telegram post using natural Amharic-led English code-switching "
        "(clear framing in Amharic, role titles/requirements/links in English).\n"
        "Use this exact structure with ONE blank line between every section (under 780 characters):\n"
        "📌 <b>[Role or Scholarship Title]</b>\n\n"
        f"{category_format}\n\n"
        "📩 Join & Share: @EthiopiaTopCompany\n\n"
        "#EthiopiaJobs #VacancyET #Scholarships2026 #CareerBoost\n\n"
        "Rules:\n"
        "- Only use details and URLs grounded in Google Search results; never invent deadlines or links.\n"
        "- Use Telegram HTML ONLY (<b>...</b> and <a href=\"https://...\">Label</a>). No ** or [brackets].\n"
        "- Output 4 relevant hashtags max."
        f"{history_clause}\n"
        "After the hashtags, output on a new line ONLY:\n"
        "IMAGE_QUERY: [2-4 English keywords for an Unsplash photo]"
    )

    raw_text = None
    last_error = None
    models_to_try = get_available_models() or ["gemini-flash-latest", "gemini-2.5-flash"]

    for model in models_to_try:
        for use_search in (True, False):
            try:
                raw_text = _call_gemini(model, prompt, use_search)
                print(f"Job post succeeded with model={model}, search={use_search} | {category_name}")
                break
            except Exception as exc:
                last_error = exc
                print(f"Job post failed ({model}, search={use_search}): {exc}")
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
        print("Unsplash fallback:", exc)
        return FALLBACK_PHOTO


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
    save_to_history(safe_caption)


if __name__ == "__main__":
    run_number = int(os.getenv("GITHUB_RUN_NUMBER", "0"))
    caption, query = fetch_job_post(run_index=run_number)
    photo_path = download_unsplash_photo(query)
    try:
        post_to_channel(caption, photo_path)
    finally:
        if photo_path == TEMP_PHOTO and os.path.exists(TEMP_PHOTO):
            os.remove(TEMP_PHOTO)
