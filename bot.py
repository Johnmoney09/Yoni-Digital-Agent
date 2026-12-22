import os
import re
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["TELEGRAM_CHANNEL_ID"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"].strip()
UNSPLASH_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
FALLBACK_PHOTO = "PHOTO_PATH.png"
TEMP_PHOTO = "post_image.jpg"

MODEL_NAME = "gemini-2.5-flash"  # Update if your API key expects a different model name


def fetch_trending_post() -> tuple[str, str]:
    prompt = (
        "Use Google Search to find ONE current, trending, or viral AI tool, technology update, "
        "business insight, or free digital skill worth learning right now.\n"
        "Write a Telegram channel post in English using this exact structure (under 900 characters):\n"
        "📌 Topic: [Short, punchy title]\n"
        "1. [Name] ([verified link if available]) - [Short value/role]\n"
        "👉 Free Tier: [Brief note on free access; remind readers to verify current limits]\n"
        "👌 How to Use: [1-2 short steps]\n"
        "👌 Example: [Short prompt or practical use case]\n"
        "After the last line, output on a new line ONLY:\n"
        "IMAGE_QUERY: [2-4 English keywords for an Unsplash photo, e.g. artificial intelligence workspace]"
    )

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{MODEL_NAME}:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
    }

    r = requests.post(url, json=payload, timeout=45)
    r.raise_for_status()
    raw_text = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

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
