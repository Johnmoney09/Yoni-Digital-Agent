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
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
FALLBACK_PHOTO = "ethiopia_top_companies_banner.png"
TEMP_PHOTO = "job_post_image.jpg"
HISTORY_FILE = "job_history.json"
HEADERS = {"User-Agent": "YoniDigitalAgent/1.0 (contact@example.com)"}

JOB_SOURCE_CHANNELS = [
    "@freelance_ethio",
    "@harmeejobs",
    "@hahujobs",
    "@Ethiojobshubs",
    "@geezjobs_ethiopia",
    "@ethioworks1",
    "@Derejaofficial",
    "@constructionvacancies",
]

SCHOLARSHIP_SOURCE_CHANNELS = [
    "@OHUB4AllET",
    "@BrightScholarship",
    "@scholarcanada",
    "@opcorners",
    "@scholarships365",
    "@Y2123",
    "@EuropeStudy",
    "@scholarshipsee",
    "@scholarship",
]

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

BLOCKED_PHOTO_TERMS = (
    "shell",
    "gas station",
    "fuel pump",
    "petrol",
    "diesel",
    "refinery",
    "casino",
    "slot",
)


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


def fetch_telegram_channel_hints(channels: list[str], max_items: int = 4) -> list[str]:
    hints: list[str] = []
    for ch in channels[:5]:
        username = ch.lstrip("@").strip()
        if not username:
            continue
        try:
            resp = requests.get(
                f"https://t.me/s/{username}",
                headers=HEADERS,
                timeout=12,
            )
            if resp.status_code != 200:
                continue
            messages = re.findall(
                r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                resp.text,
                flags=re.S,
            )
            for raw_msg in messages[-2:]:
                plain = re.sub(r"<[^>]+>", " ", raw_msg)
                plain = html.unescape(re.sub(r"\s+", " ", plain)).strip()
                if len(plain) >= 25:
                    hints.append(f"@{username}: {plain[:140]}")
                    if len(hints) >= max_items:
                        return hints
        except Exception:
            continue
    return hints


def _call_gemini(model: str, prompt: str, use_search: bool) -> tuple[str, list[str]]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4},
    }
    if use_search:
        payload["tools"] = [{"google_search": {}}]

    resp = requests.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    candidate = data["candidates"][0]
    text = candidate["content"]["parts"][0]["text"].strip()

    sources: list[str] = []
    chunks = (
        candidate.get("groundingMetadata", {})
        .get("groundingChunks", [])
    )
    for ch in chunks:
        uri = (ch.get("web") or {}).get("uri", "").strip()
        if uri.startswith("http") and uri not in sources:
            sources.append(uri)
    return text, sources


def _extract_url(caption: str) -> str | None:
    m = re.search(r'href=["\'](https?://[^"\']+)["\']', caption)
    return m.group(1).strip() if m else None


def _is_url_reachable(url: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    try:
        resp = requests.head(url, headers=HEADERS, timeout=10, allow_redirects=True)
        if resp.status_code in (403, 405) or resp.status_code >= 500:
            resp = requests.get(
                url, headers=HEADERS, timeout=12, allow_redirects=True, stream=True
            )
        return 200 <= resp.status_code < 400
    except Exception as exc:
        print(f"URL check failed for {url}: {exc}")
        return False


def _replace_apply_url(caption: str, new_url: str) -> str:
    if re.search(r'href=["\']https?://[^"\']+["\']', caption):
        return re.sub(
            r'href=["\']https?://[^"\']+["\']',
            f'href="{new_url}"',
            caption,
            count=1,
        )
    return caption


def _resolve_verified_url(caption: str, grounded_urls: list[str]) -> str | None:
    extracted = _extract_url(caption)
    if extracted and _is_url_reachable(extracted):
        return extracted

    if extracted:
        print(f"Rejecting/replacing unreachable URL: {extracted}")

    for src in grounded_urls:
        if "vertexaisearch.cloud.google.com" in src:
            continue
        if _is_url_reachable(src):
            print(f"Using grounded source URL: {src}")
            return src

    for src in grounded_urls:
        if _is_url_reachable(src):
            print(f"Using grounded redirect URL: {src}")
            return src

    return None


def _has_expired_deadline(text: str, now_utc: datetime) -> bool:
    current_year = now_utc.year
    today_date = now_utc.date()

    for match in re.finditer(
        r"(?:deadline|closing|last date|expires?|ቀነ-ገደብ)[^\n]{0,100}",
        text,
        re.IGNORECASE,
    ):
        snippet = match.group(0)
        years = [int(y) for y in re.findall(r"\b(20\d{2})\b", snippet)]
        if years and max(years) < current_year:
            return True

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


def _clean_citations(text: str) -> str:
    return re.sub(r"\s*\[\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)*\]", "", text)


def _normalize_post_header(caption: str, kind: str) -> str:
    low = caption.lower()
    is_program = any(k in low for k in ("internship", "fellowship", "scholarship", "grant"))
    lines = caption.splitlines()
    if not lines:
        return caption

    first = lines[0]
    if kind == "scholarship" or ("internship" in low and "<b>" in first):
        if "job vacancy" in low and not re.search(r"internship|fellowship|scholarship", first, re.I):
            lines[0] = "🎓 <b>Scholarship & Fellowship Alert</b>"
    elif is_program and "job vacancy" in first.lower():
        lines[0] = "🎓 <b>Internship & Opportunity Alert</b>"

    return "\n".join(lines)


def _normalize_hashtags(caption: str, kind: str) -> str:
    raw_tags = re.findall(r"#[A-Za-z0-9_]+", caption)
    blocked = {
        "#applynow",
        "#careerboost",
        "#hiringnow",
        "#studyabroad2027",
    }

    low_cap = caption.lower()
    dynamic_tags = []
    seen = set()
    for t in raw_tags:
        low = t.lower()
        if low in blocked or low in seen:
            continue
        # ከይዘቱ ጋር የማይገናኝ ዩኒቨርሲቲ tag እንዳይቀላቀል
        if "cambridge" in low and "cambridge" not in low_cap:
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

    if not any(t.lower() in {c.lower() for c in common_tags} for t in final_tags):
        final_tags = (final_tags[:3] + common_tags[:1])[:4]

    body = re.sub(r"(?:\n?\s*#[A-Za-z0-9_]+)+\s*$", "", caption).strip()
    body = re.sub(r"\n{3,}", "\n\n", body)
    tag_line = " ".join(final_tags[:5])
    combined = f"{body}\n\n{tag_line}" if tag_line else body
    return combined[:960]


def _format_html_caption(text: str) -> str:
    cleaned = _clean_citations(text)
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", cleaned, flags=re.S)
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

    ref_channels = (
        SCHOLARSHIP_SOURCE_CHANNELS if kind == "scholarship" else JOB_SOURCE_CHANNELS
    )
    tg_hints = fetch_telegram_channel_hints(ref_channels)
    extra_source_clause = ""
    if ref_channels:
        extra_source_clause += (
            f"\nOptional extra inspiration channels (do NOT restrict to these only; "
            f"also search broadly across official sites & boards): {', '.join(ref_channels)}."
        )
    if tg_hints:
        extra_source_clause += (
            "\nRecent Telegram preview snippets (treat only as optional leads; "
            "verify open status, deadline, and official URL via Google Search): "
            + " | ".join(tg_hints)
        )

    if kind == "scholarship":
        template = (
            "🎓 <b>[Flag + Scholarship / Program Name & Year]</b>\n\n"
            "🏛️ Institution & Country: [Institution + Country]\n\n"
            "📚 Degree & Field: [Degree/Program + Key fields]\n\n"
            "✅ Benefits: [Tuition, accommodation, stipend, or insurance if verified]\n\n"
            "⏳ Deadline: [Verified deadline or 'Check official page']\n\n"
            "🔗 Apply: <a href=\"URL\">Official Link</a>\n\n"
            "📩 Join: @EthioJobScholar\n\n"
            "#Scholarships2027 #StudyAbroad"
        )
        image_rule = (
            "IMAGE_QUERY: [Exact University or Institution Name + 'logo' or 'campus']"
        )
    else:
        template = (
            "💼 <b> የስራ ማስታወቂያ / Job Alert </b>\n\n"
            "🎯 Position: [Exact Job Title / Role]\n\n"
            "🏢 Company & Place: [Organization + City/Remote]\n\n"
            "📋 Requirement: [Key qualification, experience, or deadline if verified]\n\n"
            "🔗 Apply: <a href=\"URL\">Official Vacancy</a>\n\n"
            "📩 Join: @EthioJobScholar\n\n"
            "#EthiopiaJobs #VacancyET"
        )
        image_rule = (
            "IMAGE_QUERY: [Exact Company/Bank/NGO Name + 'logo' or 'headquarters']"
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
        "Do NOT include bracketed citation numbers like [1.14] or [1.17].\n"
        "Keep total length strictly UNDER 880 characters so Telegram photo caption never truncates.\n"
        f"{template}\n\n"
        "Rules:\n"
        "- Use ONLY URLs returned by Google Search grounding; NEVER guess or invent subdomains.\n"
        "- Use Telegram HTML ONLY (<b>...</b> and <a href=\"https://...\">Label</a>). No ** or [brackets].\n"
        "- Hashtags: include 1-2 common tags (#EthiopiaJobs/#VacancyET or #Scholarships2027/#StudyAbroad) "
        "plus 2-3 specific/trending tags matching the country, university, sector, or role (4-5 max)."
        f"{history_clause}{extra_source_clause}\n"
        "After the hashtags, output on a new line ONLY:\n"
        f"{image_rule}"
    )

    last_error = None
    models_to_try = get_available_models() or ["gemini-flash-latest", "gemini-2.5-flash"]

    for attempt in range(2):
        for model in models_to_try:
            try:
                candidate_text, grounded_urls = _call_gemini(model, prompt, use_search=True)
                if _has_expired_deadline(candidate_text, now_utc):
                    print(f"Skipped expired listing from {model}")
                    continue

                query_match = re.search(r"IMAGE_QUERY:\s*(.+)", candidate_text)
                image_query = query_match.group(1).strip() if query_match else default_query

                caption = re.sub(r"\n?IMAGE_QUERY:.*", "", candidate_text, flags=re.S).strip()
                caption = _normalize_post_header(caption, kind)
                caption = _normalize_hashtags(caption, kind)
                caption = _format_html_caption(caption)

                verified_url = _resolve_verified_url(caption, grounded_urls)
                if not verified_url:
                    print(f"Skipped unverified URL from {model}")
                    continue

                caption = _replace_apply_url(caption, verified_url)
                print(
                    f"Job post succeeded with model={model} (attempt={attempt + 1}) | "
                    f"{category_name} | url={verified_url}"
                )
                return caption, image_query, kind
            except Exception as exc:
                last_error = exc
                print(f"Job post failed ({model}, attempt={attempt + 1}): {exc}")

    raise RuntimeError(
        f"All Gemini attempts failed or returned expired/broken URLs: {last_error}"
    )


def _is_blocked_photo_url_or_query(text: str) -> bool:
    low = (text or "").lower()
    return any(term in low for term in BLOCKED_PHOTO_TERMS)


def _save_image_bytes(content: bytes, source_hint: str = "") -> str | None:
    if not content or len(content) < 4096:
        return None
    if _is_blocked_photo_url_or_query(source_hint):
        return None
    with open(TEMP_PHOTO, "wb") as f:
        f.write(content)
    return TEMP_PHOTO


def download_pixabay_photo(query: str) -> str | None:
    if not PIXABAY_KEY or "logo" in query.lower() or _is_blocked_photo_url_or_query(query):
        return None
    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_KEY,
                "q": query[:100],
                "image_type": "photo",
                "orientation": "horizontal",
                "per_page": 5,
                "safesearch": "true",
            },
            timeout=20,
        )
        resp.raise_for_status()
        hits = resp.json().get("hits", [])
        for hit in hits:
            tags = str(hit.get("tags", ""))
            if _is_blocked_photo_url_or_query(tags):
                continue
            url = hit.get("largeImageURL") or hit.get("webformatURL")
            if not url:
                continue
            img_resp = requests.get(url, timeout=30)
            img_resp.raise_for_status()
            saved = _save_image_bytes(img_resp.content, tags)
            if saved:
                print("Using Pixabay photo for:", query)
                return saved
    except Exception as exc:
        print("Pixabay fallback:", exc)
    return None


def download_pexels_photo(query: str) -> str | None:
    if not PEXELS_KEY or "logo" in query.lower() or _is_blocked_photo_url_or_query(query):
        return None
    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "per_page": 5, "orientation": "landscape"},
            headers={"Authorization": PEXELS_KEY},
            timeout=20,
        )
        resp.raise_for_status()
        photos = resp.json().get("photos", [])
        for p in photos:
            alt = str(p.get("alt", ""))
            if _is_blocked_photo_url_or_query(alt):
                continue
            url = p.get("src", {}).get("large2x") or p.get("src", {}).get("large")
            if not url:
                continue
            img_resp = requests.get(url, timeout=30)
            img_resp.raise_for_status()
            saved = _save_image_bytes(img_resp.content, alt)
            if saved:
                print("Using Pexels photo for:", query)
                return saved
    except Exception as exc:
        print("Pexels fallback:", exc)
    return None


def download_unsplash_photo(query: str) -> str | None:
    if not UNSPLASH_KEY or "logo" in query.lower() or _is_blocked_photo_url_or_query(query):
        return None
    try:
        resp = requests.get(
            "https://api.unsplash.com/photos/random",
            params={"query": query, "orientation": "landscape"},
            headers={"Authorization": f"Client-ID {UNSPLASH_KEY}"},
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        desc = f"{data.get('description', '')} {data.get('alt_description', '')}"
        if _is_blocked_photo_url_or_query(desc):
            return None
        img_url = data["urls"]["regular"]
        img_resp = requests.get(img_url, timeout=30)
        img_resp.raise_for_status()
        saved = _save_image_bytes(img_resp.content, desc)
        if saved:
            print("Using Unsplash photo for:", query)
            return saved
    except Exception as exc:
        print("Unsplash fallback:", exc)
    return None


def download_wikimedia_photo(query: str) -> str | None:
    if _is_blocked_photo_url_or_query(query):
        return None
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
            title = str(page.get("title", ""))
            if _is_blocked_photo_url_or_query(title):
                continue
            infos = page.get("imageinfo", [])
            if not infos:
                continue
            info = infos[0]
            mime = info.get("mime", "")
            url = info.get("url", "")
            if mime in ("image/jpeg", "image/png", "image/webp") and url:
                img_resp = requests.get(url, headers=HEADERS, timeout=30)
                img_resp.raise_for_status()
                saved = _save_image_bytes(img_resp.content, title)
                if saved:
                    print("Using Wikimedia photo for:", query)
                    return saved
    except Exception as exc:
        print("Wikimedia fallback:", exc)
    return None


def resolve_post_photo(query: str, kind: str, default_query: str) -> str:
    q_clean = (query or "").strip()
    q_low = q_clean.lower()
    wants_logo = "logo" in q_low or "unicef" in q_low

    candidates: list[str] = []
    if wants_logo:
        for cand in (
            q_clean,
            re.sub(r"\blogo\b", "emblem", q_clean, flags=re.I).strip(),
            re.sub(r"\blogo\b", "", q_clean, flags=re.I).strip(),
        ):
            if cand and not _is_blocked_photo_url_or_query(cand):
                photo = download_wikimedia_photo(cand)
                if photo:
                    return photo
        # ሎጎ ካልተገኘ ወደ ባነር ከመዝለል በፊት የድርጅቱን/የቦታውን ፎቶ ሞክር
        base_subject = re.sub(r"\b(logo|emblem)\b", "", q_clean, flags=re.I).strip()
        if base_subject:
            candidates.append(f"{base_subject} building")

    fallback_queries = (
        [q_clean, default_query, "university campus students"]
        if kind == "scholarship"
        else [q_clean, default_query, "modern corporate office"]
    )
    candidates.extend(fallback_queries)

    seen = set()
    for q in candidates:
        clean = re.sub(r"\blogo\b", "", (q or ""), flags=re.I).strip()
        if not clean or clean.lower() in seen or _is_blocked_photo_url_or_query(clean):
            continue
        seen.add(clean.lower())
        photo = (
            download_wikimedia_photo(clean)
            or download_pixabay_photo(clean)
            or download_unsplash_photo(clean)
            or download_pexels_photo(clean)
        )
        if photo:
            return photo

    return FALLBACK_PHOTO

    
    # 2) ለመደበኛ ፎቶዎች
    fallback_queries = (
        [q_clean, default_query, "university campus students"]
        if kind == "scholarship"
        else [q_clean, default_query, "modern corporate office"]
    )
    seen = set()
    for q in fallback_queries:
        clean = (q or "").strip()
        if not clean or clean.lower() in seen or _is_blocked_photo_url_or_query(clean):
            continue
        seen.add(clean.lower())
        photo = (
            download_wikimedia_photo(clean)
            or download_pixabay_photo(clean)
            or download_unsplash_photo(clean)
            or download_pexels_photo(clean)
        )
        if photo:
            return photo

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
    caption, query, kind = fetch_job_post(run_index=run_number)
    _, _, _, default_query = TOPICS[run_number % len(TOPICS)]
    photo_path = resolve_post_photo(query, kind, default_query)
    try:
        post_to_channel(caption, photo_path)
    finally:
        if photo_path == TEMP_PHOTO and os.path.exists(TEMP_PHOTO):
            os.remove(TEMP_PHOTO)
