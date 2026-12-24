from datetime import datetime, timezone
import html
import json
import os
import re
import requests

BOT_TOKEN = os.getenv("JOB_BOT_TOKEN") or os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["JOB_CHANNEL_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
UNSPLASH_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
FALLBACK_PHOTO = "ethiopia_top_companies_banner.png"
TEMP_PHOTO = "job_post_image.jpg"
HISTORY_FILE = "job_history.json"
HEADERS = {"User-Agent": "YoniDigitalAgent/1.0 (contact@example.com)"}

TOPICS = [
    (
        "Ethiopia Jobs & Vacancies",
        "job",
        (
            "verified current job vacancies in Ethiopia from Ethiopian job portals, "
            "banks, NGOs, or official company career pages via Google Search."
        ),
        "office building",
    ),
    (
        "Scholarships & Fellowships",
        "scholarship",
        (
            "verified active or upcoming scholarships, fellowships, or fully/partially "
            "funded global programs (including China/Europe/North America/exchange programs) "
            "via Google Search. Never invent deadlines or URLs."
        ),
        "university campus building",
    ),
    (
        "Remote Jobs & Internships",
        "job",
        (
            "verified remote roles, graduate trainee programs, or internships from "
            "official company vacancy pages or reputable boards via Google Search."
        ),
        "corporate office",
    ),
]


def load_recent_history(limit: int = 20) -> list[str]:
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data[-limit:] if isinstance(data, list) else []
    except Exception:
        return []


def save_to_history(caption: str, limit: int = 60) -> None:
    first_line = caption.splitlines()[0].strip() if caption.splitlines() else ""
    clean_title = re.sub(r"<[^>]+>", "", first_line).strip()
    if not clean_title:
        return
    history = load_recent_history(limit=limit)
    if clean_title not in history[-8:]:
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


def _has_expired_deadline(text: str, now_utc: datetime) -> bool:
    current_year = now_utc.year
    today_date = now_utc.date()

    # Check explicit past years near deadline/closing keywords
    for match in re.finditer(
        r"(?:deadline|closing|last date|expires?|ቀነ-ገደብ)[^\n]{0,100}",
        text,
        re.IGNORECASE,
    ):
        snippet = match.group(0)
        years = [int(y) for y in re.findall(r"\b(20\d{2})\b", snippet)]
        if years and max(years) < current_year:
            return True

        # Check YYYY-MM-DD dates
        for iso_match in re.finditer(r"\b(20\d{2})-(\d{2})-(\d{2})\b", snippet):
            try:
                d = datetime(
                    int(iso_match.group(1)),
                    int(iso_match.group(2)),
                    int(iso_match.group(3)),
                ).date()
                if d < today_date:
                    return True
            except ValueError:
                pass

        # Check Month DD, YYYY dates
        month_pattern = (
            r"\b(January|February|March|April|May|June|July|August|"
            r"September|October|November|December)\s+(\d{1,2}),?\s+(20\d{2})\b"
        )
        for m_match in re.finditer(month_pattern, snippet, re.IGNORECASE):
            try:
                d = datetime.strptime(
                    f"{m_match.group(1).title()} {int(m_match.group(2))} {m_match.group(3)}",
                    "%B %d %Y",
                ).date()
                if d < today_date:
                    return True
            except ValueError:
                pass

    return False


def _normalize_hashtags(caption: str, kind: str) -> str:
    raw_tags = re.findall(r"#[A-Za-z0-9_]+", caption)
    blocked = {
        "#applynow",
        "#careerboost",
        "#hiringnow",
        "#studyabroad2027",
    }

    dynamic_tags = []
    seen = set()
    for t in raw_tags:
        low = t.lower()
        if low in blocked or low in seen:
            continue
        seen.add(low)
        dynamic_tags.append(t)

    common_tags = (
        ["#Scholarships2027", "#StudyAbroad"]
        if kind == "scholarship"
        else ["#EthiopiaJobs", "#VacancyET"]
    )

    final_tags = dynamic_tags[:3]
    for tag in common_tags:
        low = tag.lower()
        if low not in {x.lower() for x in final_tags} and len(final_tags) < 5:
            final_tags.append(tag)

    # Ensure at least 1 common tag is always present
    if not any(t.lower() in {c.lower() for c in common_tags} for t in final_tags):
        final_tags = (final_tags[:3] + common_tags[:1])[:4]

    body = re.sub(r"(?:\n?\s*#[A-Za-z0-9_]+)+\s*$", "", caption).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    tag_line = " ".join(final_tags[:5])
    combined = f"{body}\n\n{tag_line}" if tag_line else body
    return combined[:960]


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


def fetch_job_post(run_index: int = 0) -> tuple[str, str, str]:
    category_name, kind, category_rule, default_query = TOPICS[run_index % len(TOPICS)]
    recent_history = load_recent_history()
    history_clause = (
        f"\nDo NOT repeat any of these recent listings: {', '.join(recent_history)}."
        if recent_history
        else ""
    )

    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%B %d, %Y")
    today_iso = now_utc.strftime("%Y-%m-%d")
    now_utc_str = now_utc.strftime("%Y-%m-%d %H:%M UTC")

    if kind == "scholarship":
        template = (
            "🎓 <b>[Flag + Scholarship / Program Name & Year]</b>\n\n"
            "🏛️ Institution & Country: [Institution + Country]\n\n"
            "📚 Degree & Field: [Degree/Program + Key fields]\n\n"
            "✅ Benefits: [Tuition, accommodation, stipend, or insurance if verified]\n\n"
            "⏳ Deadline: [Verified deadline or 'Check official page']\n\n"
            "🔗 Apply: <a href=\"URL\">Official Link</a>\n\n"
            "📩 Join: @EthiopiaTopCompany\n\n"
            "#FullyFunded #Scholarships2027 #StudyAbroad #ApplyNow"
        )
        image_rule = (
            "IMAGE_QUERY: [Exact University or Institution Name + 'campus' or 'building' or 'logo']"
        )
    else:
        template = (
            "💼 <b>[Job Vacancy Alert]</b>\n\n"
            "🎯 Position: [Exact Job Title / Role]\n\n"
            "🏢 Company & Place: [Organization + City/Remote]\n\n"
            "📋 Requirement: [Key qualification, experience, or deadline if verified]\n\n"
            "🔗 Apply: <a href=\"URL\">Official Vacancy</a>\n\n"
            "📩 Join: @EthiopiaTopCompany\n\n"
            "#EthiopiaJobs #VacancyET #CareerBoost #HiringNow"
        )
        image_rule = (
            "IMAGE_QUERY: [Exact Company/Bank/NGO Name + 'building' or 'headquarters' or 'logo']"
        )

        prompt = (
        f"Use Google Search to find ONE real, verified item for category: {category_name}. "
        f"Focus strictly on: {category_rule}.\n"
        f"Current posting time: {now_utc_str} (date: {today_str} / {today_iso}). "
        "CRITICAL DEADLINE RULE: Only select a listing that is still open at this exact posting time "
        f"and whose application deadline is on or after {today_iso} (or explicitly ongoing/rolling "
        "with no expired date). Never post expired, closed, or past-deadline listings.\n"
        "Write a Telegram post using natural Amharic-led English code-switching "
        "(clear Amharic labels/framing, accurate English titles, institutions, and links).\n"
        "Keep total length strictly UNDER 880 characters so Telegram photo caption never truncates.\n"
        f"{template}\n\n"
        "Rules:\n"
        "- Only use facts and URLs grounded in Google Search results; never invent deadlines or links.\n"
        "- Use Telegram HTML ONLY (<b>...</b> and <a href=\"https://...\">Label</a>). No ** or [brackets].\n"
        "- Hashtags: include 1-2 common tags (#EthiopiaJobs/#VacancyET or #Scholarships2027/#StudyAbroad) "
        "plus 2-3 specific/trending tags matching the country, university, sector, or role (4-5 max)."
        f"{history_clause}\n"
        "After the hashtags, output on a new line ONLY:\n"
        f"{image_rule}"
    )

    raw_text = None
    last_error = None
    models_to_try = get_available_models() or ["gemini-flash-latest", "gemini-2.5-flash"]

    for model in models_to_try:
        for use_search in (True, False):
            try:
                candidate_text = _call_gemini(model, prompt, use_search)
                if _has_expired_deadline(candidate_text, now_utc):
                    print(f"Skipped expired listing from {model} (search={use_search})")
                    continue
                raw_text = candidate_text
                print(f"Job post succeeded with model={model}, search={use_search} | {category_name}")
                break
            except Exception as exc:
                last_error = exc
                print(f"Job post failed ({model}, search={use_search}): {exc}")
        if raw_text:
            break

    if not raw_text:
        raise RuntimeError(f"All Gemini attempts failed or returned expired listings: {last_error}")

    query_match = re.search(r"IMAGE_QUERY:\s*(.+)", raw_text)
    image_query = query_match.group(1).strip() if query_match else default_query

    caption = re.sub(r"\n?IMAGE_QUERY:.*", "", raw_text, flags=re.S).strip()
    caption = _normalize_hashtags(caption, kind)
    caption = _format_html_caption(caption)
    return caption, image_query, kind


def download_wikimedia_photo(query: str) -> str | None:
    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": query,
                "gsrlimit": 5,
                "prop": "imageinfo",
                "iiprop": "url|mime",
                "format": "json",
            },
            headers=HEADERS,
            timeout=20,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            infos = page.get("imageinfo", [])
            if not infos:
                continue
            info = infos[0]
            mime = info.get("mime", "")
            url = info.get("url", "")
            if mime in ("image/jpeg", "image/png", "image/webp") and url:
                img_resp = requests.get(url, headers=HEADERS, timeout=30)
                img_resp.raise_for_status()
                if len(img_resp.content) < 2048:
                    continue
                with open(TEMP_PHOTO, "wb") as f:
                    f.write(img_resp.content)
                print("Using Wikimedia photo for:", query)
                return TEMP_PHOTO
    except Exception as exc:
        print("Wikimedia fallback:", exc)
    return None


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
        print("Using Unsplash photo for:", query)
        return TEMP_PHOTO
    except Exception as exc:
        print("Unsplash fallback:", exc)
        return FALLBACK_PHOTO


def post_to_channel(caption: str, photo_path: str) -> None:
    if not os.path.exists(photo_path):
        raise FileNotFoundError(f"Photo not found: {photo_path}")

    safe_caption = html.unescape(caption)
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
    caption, query, _kind = fetch_job_post(run_index=run_number)
    photo_path = download_wikimedia_photo(query) or download_unsplash_photo(query)
    try:
        post_to_channel(caption, photo_path)
    finally:
        if photo_path == TEMP_PHOTO and os.path.exists(TEMP_PHOTO):
            os.remove(TEMP_PHOTO)
