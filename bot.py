import datetime
import os
import requests

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHANNEL_ID = os.environ["TELEGRAM_CHANNEL_ID"]
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
PHOTO_PATH = "1000023121.jpg"

TOPICS = [
    ("ቴክኖሎጂ እና AI", "ለዕለታዊ ስራ እና ፍጥነት የሚጠቅም 1 የAI ወይም productivity ዘዴ በ3 አጭር ነጥብ ግለጽ።"),
    ("ነፃ ክህሎት እና ስልጠና", "ጀማሪዎች በነፃ ሊጀምሩት የሚችሉ አንድ ጠቃሚ የዲጂታል ክህሎት (ለምሳሌ Excel, UI/UX, basic coding, copywriting) በ3 አጭር ነጥብ ግለጽ።"),
    ("Business Insider", "በኦንላይን ገቢ፣ freelancing ወይም digital service ውስጥ የሚሰራ 1 ተግባራዊ የቢዝነስ ምክር በ3 አጭር ነጥብ ግለጽ።"),
    ("የገበያ ጥንቃቄ እና እድገት", "ዲጂታል ግብይት እና ኦንላይን ስራ ላይ ከስህተት የሚጠብቅ 1 ጥንቃቄ እና ፈጣን ምክር በ3 አጭር ነጥብ ግለጽ።"),
]

def generate_caption() -> str:
    day_index = datetime.datetime.now(datetime.timezone.utc).weekday() % len(TOPICS)
    title, instruction = TOPICS[day_index]

    fallback = (
        f"⚡ {title}\n"
        "• ትንሽ ነገር ዛሬ ጀምር፣ በተከታታይ አሻሽል\n"
        "• ራስህን የምትለካበት 1 ትንሽ ፕሮጀክት ስራ\n"
        "• ታማኝነት እና ግልጽ አገልግሎት ደንበኛ ያቆያሉ\n\n"
        "📩 Contact: @DigitalJON"
    )

    if not GEMINI_API_KEY:
        return fallback

    prompt = (
        f"ርዕስ: {title}\n"
        f"ተልዕኮ: {instruction}\n"
        "መስፈርቶች:\n"
        "- በአማርኛ ጻፍ፣ በጣም አጭር እና ተነባቢ ይሁን (ከ110 ቃላት አይብለጥ)።\n"
        "- ሊንክ ወይም የውሸት ነፃ ኮርስ ቃል ገባ አታካትት።\n"
        "- መጨረሻ ላይ '📩 Contact: @DigitalJON' አስቀምጥ።"
    )

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    )
    payload = {"contents": [{"parts": [{"text": prompt}]}]}

    try:
        r = requests.post(url, json=payload, timeout=30)
        r.raise_for_status()
        data = r.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        return text[:950] if text else fallback
    except Exception as exc:
        print("Gemini fallback used:", exc)
        return fallback

def post_to_channel(caption: str) -> None:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    with open(PHOTO_PATH, "rb") as img:
        resp = requests.post(
            url,
            data={"chat_id": CHANNEL_ID, "caption": caption},
            files={"photo": img},
            timeout=30,
        )
    print(resp.status_code, resp.text)
    resp.raise_for_status()

if __name__ == "__main__":
    caption = generate_caption()
    post_to_channel(caption)
