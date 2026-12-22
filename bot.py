import os
import re
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["TELEGRAM_CHANNEL_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
UNSPLASH_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
FALLBACK_PHOTO = "PHOTO_PATH.png"
TEMP_PHOTO = "post_image.jpg"

TOPICS = [
    "AI tools and workflows",
    "digital skills and free courses",
    "business and growth insights",
    "technology updates and developer/creator tools",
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


def fetch_trending_post(run_index: int = 0) -> tuple[str, str]:
    focus_area = TOPICS[run_index % len(TOPICS)]

    prompt = (
        f"Use Google Search to find ONE current, trending, or viral item in: {focus_area}. "
        "It can cover tech, business, skills, AI tools, or broader digital trends.\n"
        "Write a Telegram channel post in English using this exact structure (under 850 characters):\n"
        "📌 [Title:] [Short, punchy title]\n"
        "1. [Name] ([verified link if available]) - [Short value/role]\n"
        "👉 Free Tier / Takeaway: [Brief note on free access or key insight; remind readers to verify current limits]\n"
        "👌 How to Use: [1-2 short steps]\n"
        "👌 Example: [Short prompt or practical use case]\n"
        "📩 Join : @YoNiDigital1\n\n"
        "After the last line, output on a new line ONLY:\n"
        "IMAGE_QUERY: [2-4 English keywords for an Unsplash photo, e.g. artificial intelligence workspace]"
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
                print(f"Gemini succeeded with model={model}, search={use_search}")
                break
            except Exception as exc:
                last_error = exc
                print(f"Gemini failed ({model}, search={use_search}): {exc}")
        if raw_text:
            break

    if not raw_text:
        raise RuntimeError(f"All Gemini attempts failed: {last_error}")

    query_match = re.search(r"IMAGE_QUERY:\s*(.+)", raw_text)
    image_query = query_match.group(1).strip() if query_match else "technology digital business"

    caption = re.sub(r"\n?IMAGE_QUERY:.*", "", raw_text, flags=re.S).strip()
    caption = caption[:1000]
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


def post_to_channel(caption: str, photo_path: str) -> None:
    if not os.path.exists(photo_path):
        raise FileNotFoundError(f"Photo not found: {photo_path}")

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    with open(photo_path, "rb") as img:
        resp = requests.post(
            url,
            data={"chat_id": CHANNEL_ID, "caption": caption},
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
        post_to_channel(caption, photo_path)
    finally:
        if photo_path == TEMP_PHOTO and os.path.exists(TEMP_PHOTO):
            os.remove(TEMP_PHOTO)
