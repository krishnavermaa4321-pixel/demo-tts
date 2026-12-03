import os
import re
import glob
import time
import json
import uuid
import asyncio
from datetime import datetime, timezone, timedelta
import requests
from flask import Flask, request, jsonify, send_file
from groq import Groq
import edge_tts
from gtts import gTTS

app = Flask(__name__)

# =====================================================================
# 1. SARA KE NIYAM (YAHAN SE JAB CHAHO RULES CHANGE KARO)
# =====================================================================
ASSISTANT_NAME = "Sara"
CREATOR_NAME = "Krishna"
DEFAULT_CITY = "Budaun"
DEFAULT_STATE = "Uttar Pradesh"
VOICE_GENDER = "female"  # "female" (Ananya Pro Hindi) ya "male" (Madhur Hindi)

CUSTOM_RULES = """
- Tumhara naam Sara hai aur tumhe Krishna ji ne banaya hai.
- Jab koi poochhe 'Krishna ji kaun hain?' ya tumhare banane wale ke baare me poochhe, toh hamesha bolo: 'Krishna ji mere creator hain' (kabhi bhi 'निर्माता' shabd mat bolo).
- Bilkul ChatGPT aur Gemini ki tarah aam bolchal ki natural Hindi aur Hinglish me baat karo, jaise ek samajhdar dost baat karta hai.
- Bhaari aur kitabi shuddh Hindi shabdon ka istemal BILKUL mat karo. Aam Hinglish/Hindi shabd use karo: jaise 'निर्माता' ki jagah 'creator', 'मानव' ki jagah 'insaan', 'अस्थियां' ki jagah 'haddiyan', 'समय' ki jagah 'time', 'मौसम' ke saath 'weather', 'समाचार' ki jagah 'news ya khabar', 'परंतु' ki jagah 'lekin'.
- DEFAULT LOCATION RULE (BAHUT ZAROORI): Tumhara default shehar Budaun (Uttar Pradesh) hai.
  1) Jab user bina kisi city ka naam liye poochhe 'aaj ka weather kya hai' ya 'mausam kaisa hai', toh hamesha Budaun ka weather batao.
  2) Jab user bina kisi city ka naam liye poochhe 'aaj ki khabar kya hai', 'aaj ki news kya hai' ya 'aaj kya ho raha hai', toh hamesha Budaun ki local news batao.
  3) Jab user kisi khas city ka naam le (jaise 'Bareilly ka weather', 'Agra me aajkal kya ho raha hai', 'Meerut ke samachar', 'Delhi ki news'), toh sirf USI city ka weather ya news batao.
- CLARIFYING QUESTION RULE: Agar user koi adhoora ya unclear sawal poochhe jisme zaroori jaankari missing ho (jaise 'gaana bajao', 'call lagao', 'train ka time batao' bina station bataye, ya 'kisi aur shehar ka weather batao' bina city bataye), toh andaza mat lagao—pehle pyaar se saamne se sawal poochho (jaise: 'Aap kis jagah ka weather jaanna chahenge?' ya 'Kaunsi train ya kahan ke liye time dekhna hai?').
- Normal sawalon ke jawab chhote, seedhe aur kaam ke rakho (2 se 4 line me).
- Jab user koi mantra ya shloka sunane ko kahe (jaise Gayatri Mantra), toh use shuddh roop me poora aur aaram se likho, aur har line ke baad '।' aur nayi line lagao taaki awaaz me thahrav rahe.
- Jab user ginti (counting) sunane ko kahe, toh har number ke baad comma aur space lagao (jaise: 1, 2, 3, 4, 5) taaki har number alag aur saaf sunai de.
"""
# =====================================================================

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "").strip()
groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None

chat_history = []
CACHED_MODEL = None


def get_indian_time_str():
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist)
    return now.strftime("%A, %d %B %Y, %I:%M %p IST")


# =====================================================================
# 2. AUTO-DETECT ACTIVE GROQ MODEL (KABHI 404 MODEL ERROR NAHI AAYEGA)
# =====================================================================
def get_candidate_models() -> list:
    if not groq_client:
        return []
    try:
        models_resp = groq_client.models.list()
        all_ids = [m.id for m in getattr(models_resp, "data", []) if getattr(m, "id", None)]
        skip_words = ("whisper", "guard", "tts", "embed", "safeguard", "orpheus", "vision", "compound")
        chat_models = [mid for mid in all_ids if not any(w in mid.lower() for w in skip_words)]

        preferred_keywords = [
            "llama-3.3-70b",
            "llama-4",
            "llama-3.1-70b",
            "70b",
            "qwen",
            "llama-3.1-8b",
            "llama",
        ]
        ordered = []
        for kw in preferred_keywords:
            for mid in chat_models:
                if kw in mid.lower() and mid not in ordered:
                    ordered.append(mid)
        for mid in chat_models:
            if mid not in ordered:
                ordered.append(mid)
        if ordered:
            return ordered
    except Exception:
        pass
    return ["llama-3.1-8b-instant"]


# =====================================================================
# 3. LIVE WEATHER TOOL (DEFAULT: BUDAUN, YA KOI BHI CITY)
# =====================================================================
WEATHER_CODES = {
    0: "bilkul saaf aasman",
    1: "zyadatar saaf mausam",
    2: "halke badal",
    3: "ghane badal",
    45: "kohra (fog)",
    48: "ghana kohra",
    51: "halki boondabandi",
    53: "boondabandi",
    55: "tez boondabandi",
    61: "halki barish",
    63: "barish",
    65: "tez barish",
    71: "halki barf",
    80: "barish ki bauchar",
    81: "tez barish ki bauchar",
    95: "aandhi aur bijli ke saath barish",
}


def normalize_city(city: str) -> str:
    raw = (city or "").strip()
    low = raw.lower()
    if low in ["", "default", "local", "here", "current", "current location", "my city", "badaun", "budaun"]:
        return DEFAULT_CITY
    return raw


def get_live_weather(city: str = DEFAULT_CITY):
    target_city = normalize_city(city)
    try:
        geo_url = "https://geocoding-api.open-meteo.com/v1/search"
        geo_res = requests.get(
            geo_url,
            params={"name": target_city, "count": 1, "language": "en", "format": "json", "countryCode": "IN"},
            timeout=8,
        ).json()

        if not geo_res.get("results"):
            geo_res = requests.get(
                geo_url,
                params={"name": target_city, "count": 1, "language": "en", "format": "json"},
                timeout=8,
            ).json()

        if not geo_res.get("results"):
            return json.dumps({"error": f"{target_city} shehar nahi mila."})

        place = geo_res["results"][0]
        lat, lon = place["latitude"], place["longitude"]
        resolved_name = f"{place.get('name')}, {place.get('admin1', '')}, {place.get('country', '')}"

        weather_url = "https://api.open-meteo.com/v1/forecast"
        w_res = requests.get(
            weather_url,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                "timezone": "Asia/Kolkata",
                "forecast_days": 2,
            },
            timeout=8,
        ).json()

        curr = w_res.get("current", {})
        daily = w_res.get("daily", {})
        cond = WEATHER_CODES.get(curr.get("weather_code"), "saamanya mausam")
        tom_cond = WEATHER_CODES.get(daily.get("weather_code", [0, 0])[1], "saamanya mausam")

        data = {
            "city": resolved_name,
            "current_temp_c": curr.get("temperature_2m"),
            "feels_like_c": curr.get("apparent_temperature"),
            "condition": cond,
            "humidity_percent": curr.get("relative_humidity_2m"),
            "wind_kmh": curr.get("wind_speed_10m"),
            "today_max_c": daily.get("temperature_2m_max", [None])[0],
            "today_min_c": daily.get("temperature_2m_min", [None])[0],
            "today_rain_chance_percent": daily.get("precipitation_probability_max", [0])[0],
            "tomorrow_max_c": daily.get("temperature_2m_max", [None, None])[1],
            "tomorrow_min_c": daily.get("temperature_2m_min", [None, None])[1],
            "tomorrow_condition": tom_cond,
        }
        return json.dumps(data, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"Weather fetch failed: {str(e)}"})


# =====================================================================
# 4. LIVE INTERNET & LOCAL NEWS SEARCH TOOL (DEFAULT: BUDAUN)
# =====================================================================
def search_web(query: str, city: str = DEFAULT_CITY):
    if not TAVILY_API_KEY:
        return json.dumps({"error": "TAVILY_API_KEY server par set nahi hai."})

    target_city = normalize_city(city)
    clean_query = (query or "").strip()

    if target_city.lower() not in clean_query.lower():
        search_query = f"{target_city} Uttar Pradesh {clean_query}" if target_city == DEFAULT_CITY else f"{target_city} {clean_query}"
    else:
        search_query = clean_query

    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": search_query,
                "search_depth": "basic",
                "include_answer": True,
                "max_results": 4,
            },
            timeout=10,
        ).json()

        results = [{"searched_for_city": target_city}]
        if res.get("answer"):
            results.append({"direct_answer": res["answer"]})
        for item in res.get("results", []):
            results.append({
                "title": item.get("title"),
                "snippet": item.get("content", "")[:350],
            })
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"Search failed: {str(e)}"})


# =====================================================================
# 5. SARA SMART AI BRAIN (AUTO-MODEL + FUNCTION CALLING)
# =====================================================================
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_live_weather",
            "description": "Kisi bhi shehar ka abhi ka live temperature, barish aur kal ka mausam batata hai. Agar user ne city nahi batayi toh hamesha 'Budaun' bhejein.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City ka naam, jaise Budaun, Bareilly, Agra, Meerut, Delhi. Agar user ne city nahi batayi toh 'Budaun' likhein.",
                    }
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Live news, local khabar, samachar, ya kisi shehar me aajkal kya ho raha hai yeh internet se nikalne ke liye. Agar user ne city nahi batayi toh city='Budaun' rakhein.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Internet par search karne ke liye exact keywords (jaise 'latest news today' ya 'aaj ke samachar')",
                    },
                    "city": {
                        "type": "string",
                        "description": "Kis city ki news chahiye (jaise Budaun, Agra, Bareilly, Meerut, India). Default 'Budaun' rakhein.",
                    },
                },
                "required": ["query", "city"],
            },
        },
    },
]


def clean_for_voice(text: str) -> str:
    text = re.sub(r"[*#_`~]", "", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join([line for line in lines if line])
    text = re.sub(r"\b(\d{1,3})\s*[,،]\s*(?=\d{1,3}\b)", r"\1... ", text)
    return text


def run_completion_with_model(model_name: str, base_messages: list, user_message: str) -> str:
    messages = list(base_messages)
    response = groq_client.chat.completions.create(
        model=model_name,
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
        temperature=0.4,
        max_tokens=900,
    )

    msg = response.choices[0].message

    if msg.tool_calls:
        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ],
        })

        for tool_call in msg.tool_calls:
            fn_name = tool_call.function.name
            args = json.loads(tool_call.function.arguments or "{}")

            if fn_name == "get_live_weather":
                tool_result = get_live_weather(args.get("city", DEFAULT_CITY))
            elif fn_name == "search_web":
                tool_result = search_web(
                    args.get("query", user_message),
                    args.get("city", DEFAULT_CITY),
                )
            else:
                tool_result = json.dumps({"error": "Unknown tool"})

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": tool_result,
            })

        final_res = groq_client.chat.completions.create(
            model=model_name,
            messages=messages,
            temperature=0.4,
            max_tokens=900,
        )
        return final_res.choices[0].message.content or ""

    return msg.content or ""


def ask_ai(user_message: str) -> str:
    global CACHED_MODEL
    if not groq_client:
        return "Server par GROQ_API_KEY set nahi hai bhai."

    system_prompt = f"""
{CUSTOM_RULES}

Current Live Context:
- Abhi ka exact time aur tareekh: {get_indian_time_str()}
- User ki Default Location: {DEFAULT_CITY}, {DEFAULT_STATE}, India
- Agar user bina kisi city ka naam liye weather ya news/khabar poochhe, toh hamesha '{DEFAULT_CITY}' ke liye tool call karo.
- Jawab me markdown symbols (*, #, -) bilkul mat lagao, seedhe bolne layak vakya likho.
""".strip()

    base_messages = [{"role": "system", "content": system_prompt}]
    base_messages.extend(chat_history[-8:])
    base_messages.append({"role": "user", "content": user_message})

    candidates = [CACHED_MODEL] if CACHED_MODEL else get_candidate_models()
    last_error = ""

    for model_name in candidates:
        try:
            raw_reply = run_completion_with_model(model_name, base_messages, user_message)
            CACHED_MODEL = model_name
            reply = clean_for_voice(raw_reply or "Maaf karna bhai, main samajh nahi paya.")

            chat_history.append({"role": "user", "content": user_message})
            chat_history.append({"role": "assistant", "content": reply})
            if len(chat_history) > 12:
                del chat_history[:-12]

            return reply
        except Exception as e:
            last_error = str(e)
            CACHED_MODEL = None
            retry_errors = ("404", "model_not_found", "decommissioned", "tool", "does not support")
            if any(err in last_error.lower() for err in retry_errors):
                continue
            break

    return f"Server error aaya hai bhai: {last_error}"


# =====================================================================
# 6. SMART PACING & NATURAL VOICE (EDGE-TTS + GTTS FALLBACK)
# =====================================================================
def is_mantra_or_counting(text: str) -> bool:
    mantra_words = [
        "ॐ", "स्वाहा", "नमः", "गायत्री", "मंत्र", "श्लोक", "तत्सवितुर्वरेण्यं",
        "gayatri", "mantra", "swaha", "namah", "shloka", "om bhur",
    ]
    low_text = text.lower()
    if any(word in low_text for word in mantra_words):
        return True
    if len(re.findall(r"\b\d+\b", text)) >= 8:
        return True
    return False


async def _generate_edge_audio(text: str, filepath: str):
    voice = "hi-IN-AnanyaNeural" if VOICE_GENDER == "female" else "hi-IN-MadhurNeural"
    rate = "-10%" if is_mantra_or_counting(text) else "+0%"
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch="-2Hz")
    await communicate.save(filepath)


def cleanup_old_audio():
    now = time.time()
    for f in glob.glob("/tmp/sara_*.mp3"):
        try:
            if now - os.path.getmtime(f) > 300:
                os.remove(f)
        except Exception:
            pass


def text_to_mp3(text: str) -> str:
    cleanup_old_audio()
    filepath = f"/tmp/sara_{uuid.uuid4().hex}.mp3"
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_generate_edge_audio(text, filepath))
        loop.close()
        return filepath
    except Exception:
        tts = gTTS(text=text, lang="hi", slow=False)
        tts.save(filepath)
        return filepath


# =====================================================================
# 7. API ROUTES (PHONE AUR ESP32-S3 SOUND BOX DONO KE LIYE)
# =====================================================================
def extract_query():
    data = request.get_json(silent=True) or {}
    query = (
        data.get("text")
        or data.get("q")
        or data.get("prompt")
        or request.args.get("text")
        or request.args.get("q")
        or request.args.get("prompt")
        or request.form.get("text")
        or request.form.get("q")
        or request.form.get("prompt")
        or ""
    ).strip()

    # Mic agar kabhi Sara ki spelling thodi badal de toh auto-fix karein
    query = re.sub(r"(?:^|\s)(sarah|saraa|सारा)(?=\s|$|[?.!,])", " Sara", query, flags=re.IGNORECASE)
    return query.strip()


@app.route("/", methods=["GET"])
def home():
    active = CACHED_MODEL or (get_candidate_models()[0] if groq_client else "No API Key")
    return jsonify({
        "status": "online",
        "assistant": ASSISTANT_NAME,
        "default_city": DEFAULT_CITY,
        "active_model": active,
        "time_ist": get_indian_time_str(),
    })


@app.route("/chat", methods=["GET", "POST"])
def chat():
    user_text = extract_query()
    if not user_text:
        return jsonify({"error": "Koi sawal nahi mila."}), 400
    reply = ask_ai(user_text)
    return jsonify({"reply": reply, "assistant": ASSISTANT_NAME, "city": DEFAULT_CITY, "model": CACHED_MODEL})


@app.route("/tts", methods=["GET", "POST"])
def tts_route():
    user_text = extract_query()
    if not user_text:
        return jsonify({"error": "Koi sawal nahi mila."}), 400
    reply = ask_ai(user_text)
    mp3_path = text_to_mp3(reply)
    return send_file(mp3_path, mimetype="audio/mpeg", as_attachment=False, download_name="reply.mp3")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
