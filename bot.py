import os
import re
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["TELEGRAM_CHANNEL_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
UNSPLASH_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
FALLBACK_PHOTO = "PHOTO_PATH.png"
TEMP_PHOTO = "post_image.jpg"

CANDIDATE_MODELS = [
    "gemini-2.0-flash",
    "gemini-1.5-flash",
    "gemini-2.5-flash",
]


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


def fetch_trending_post() -> tuple[str, str]:
    prompt = (
        "Find ONE current, trending, or viral AI tool, technology update, "
        "business insight, or free digital skill worth learning right now.\n"
        "Write a Telegram channel post in English using this exact structure (under 850 characters):\n"
        "📌 Topic: [Short, punchy title]\n"
        "1. [Name] ([verified link if available]) - [Short value/role]\n"
        "👉 Free Tier: [Brief note on free access; remind readers to verify current limits]\n"
        "👌 How to Use: [1-2 short steps]\n"
        "👌 Example: [Short prompt or practical use case]\n"
        "📩 Contact: @DigitalJON\n\n"
        "After the last line, output on a new line ONLY:\n"
        "IMAGE_QUERY: [2-4 English keywords for an Unsplash photo, e.g. artificial intelligence workspace]"
    )

    raw_text = None
    last_error = None

    for model in CANDIDATE_MODELS:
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
        print(f"All Gemini attempts failed, using fallback caption: {last_error}")
        fallback_caption = (
            "📌 Topic: Free AI Workflows for Daily Productivity\n"
            "1. Perplexity (https://www.perplexity.ai) - Fast cited research\n"
            "👉 Free Tier: Basic searches are free; verify current limits on site.\n"
            "👌 How to Use: Enter your topic and review cited sources.\n"
            "👌 Example: Summarize top digital skills for freelancers.\n"
            "📩 Contact: @DigitalJON"
        )
        return fallback_caption[:1000], "technology workspace"

    query_match = re.search(r"IMAGE_QUERY:\s*(.+)", raw_text)
    image_query = query_match.group(1).strip() if query_match else "technology digital business"

    caption = re.sub(r"\n?IMAGE_QUERY:\s*.+", "", raw_text).strip()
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
    caption, query = fetch_trending_post()
    photo_path = download_unsplash_photo(query)
    post_to_channel(caption, photo_path)
