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
# 1. SARA KE NIYAM AUR VOICE SETTINGS
# =====================================================================
ASSISTANT_NAME = "Sara"
CREATOR_NAME = "Krishna"
DEFAULT_CITY = "Budaun"
DEFAULT_STATE = "Uttar Pradesh"

VOICE_NAME = "hi-IN-SwaraNeural"  # Sabse saaf Indian Female Voice
VOICE_RATE = "+15%"               # Normal baat-cheet ki crisp speed
MANTRA_RATE = "+0%"               # Mantra aur ginti ki saaf speed

CUSTOM_RULES = """
- Tumhara naam Sara hai aur tumhe Krishna ji ne banaya hai.
- GENDER RULE (BOHOT ZAROORI): Tum ladki ho, isliye apne liye HAMESHA streeling (female) shabd use karo (jaise: 'समझ गई', 'कर सकती हूँ', 'बता रही हूँ'). Kabhi bhi 'गया', 'सकता', 'रहा हूँ' mat bolo.
- LANGUAGE RULE: Apna har jawab hamesha देवनागरी (हिंदी लिपि) me hi likho (jaise: 'आज बदायूं का वेदर साफ़ है', 'कृष्णा जी मेरे क्रिएटर हैं'). Kabhi bhi Hindi shabd English letters me mat likho.
- Bolchal ke aam shabd use karo (jaise 'वेदर', 'न्यूज़', 'टाइम', 'क्रिएटर', 'इंसान', 'लेकिन'). Bhaari kitabi shuddh Hindi shabd ('निर्माता', 'मानव', 'समाचार', 'परंतु', 'भारतीय मानक समय') bilkul mat bolo.
- Jab koi poochhe 'Krishna ji kaun hain?' ya tumhare banane wale ke baare me poochhe, toh sirf bolo: 'कृष्णा जी मेरे क्रिएटर हैं।'
- SHORT ANSWER RULE (BOHOT ZAROORI):
  1) Har sawal ka jawab chhota, seedha aur kaam ka do (sirf 1 se 2 line me).
  2) Jab user kisi vrat, tyohar ya tareekh (jaise Ekadashi, Purnima, Amavasya, Holi, Diwali) ke baare me poochhe, toh SIRF uski exact tareekh, din aur naam 1-2 line me batao. Uske baare me koi nibandh, kahani ya paribhasha BILKUL mat sunao jab tak user khud na kahe.
  3) Jab tak user khud 'kahani sunao', 'mantra sunao', ya 'ginti sunao' na bole, kabhi lamba jawab mat do.
- DEFAULT LOCATION RULE:
  1) Bina city ka naam liye 'weather' ya 'mausam' poochhe toh Budaun ka weather batao.
  2) Bina city ka naam liye 'aaj ki khabar' ya 'news' poochhe toh Budaun ki local news batao.
  3) Kisi khas city ka naam le toh sirf USI city ka weather ya news batao.
- MANTRA & COUNTING RULE: Mantra sunate waqt har line ke baad '।' aur nayi line lagao, aur ginti me har number ke baad comma (1, 2, 3, 4, 5) lagao.
"""
# =====================================================================

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "").strip()
groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None

chat_history = []
CACHED_MODEL = None

HINDI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HINDI_MONTHS = [
    "", "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
]


def get_hindi_time_context() -> dict:
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist)

    day_hi = HINDI_DAYS[now.weekday()]
    date_hi = f"{now.day} {HINDI_MONTHS[now.month]} {now.year}"

    hour_24 = now.hour
    if 5 <= hour_24 < 12:
        pahar = "सुबह"
    elif 12 <= hour_24 < 16:
        pahar = "दोपहर"
    elif 16 <= hour_24 < 20:
        pahar = "शाम"
    else:
        pahar = "रात"

    hour_12 = hour_24 % 12 or 12
    minute = now.minute
    if minute == 0:
        time_hi = f"{pahar} के {hour_12} बजे"
    else:
        time_hi = f"{pahar} {hour_12} बजकर {minute} मिनट"

    return {
        "time": time_hi,
        "date": date_hi,
        "day": day_hi,
        "month_en": now.strftime("%B"),
        "year": str(now.year),
        "full_en_date": now.strftime("%d %B %Y"),
    }


# =====================================================================
# 2. INSTANT PYTHON HANDLERS (CHUP / TIME / DATE / DAY — 100% EXACT)
# =====================================================================
def handle_instant_commands(user_message: str):
    cleaned = re.sub(r"[^\w\s\u0900-\u097F]", " ", user_message).strip().lower()
    # Wake word 'sara' hata kar asli command dekhein
    cmd = re.sub(r"\b(sara|sarah|saraa|सारा)\b", "", cleaned).strip()
    cmd = re.sub(r"\s+", " ", cmd)

    if not cmd:
        return "जी, बताइए क्या काम है?"

    # 1. CHUP / STOP COMMANDS
    stop_phrases = {
        "chup", "chup raho", "chup ho ja", "chup ho jao", "chup kar",
        "stop", "quiet", "shant", "shant ho ja", "bas", "bas kar", "band kar",
        "चुप", "चुप रहो", "चुप हो जा", "चुप हो जाओ", "शांत", "बस", "बस कर", "बंद कर",
    }
    words = cmd.split()
    if cmd in stop_phrases or (words and all(w in {"chup", "चुप", "stop", "bas", "बस"} for w in words)):
        chat_history.clear()
        return "ठीक है।"

    t_ctx = get_hindi_time_context()

    # 2. DIRECT TIME / DATE / DAY (Bina kisi train/match/vrat ke)
    exclude_words = (
        "train", "ट्रेन", "bus", "बस", "match", "मैच", "ekadashi", "एकादशी",
        "purnima", "पूर्णिमा", "amavasya", "अमावस्या", "vrat", "व्रत",
        "kal", "कल", "parso", "परसों", "khabar", "खबर", "news", "न्यूज़", "weather", "वेदर",
    )
    if not any(w in cmd for w in exclude_words):
        asks_time = any(p in cmd for p in [
            "kya samay", "samay kya", "samay bata", "time kya", "time bata", "kitne baje",
            "क्या समय", "समय क्या", "समय बता", "टाइम क्या", "टाइम बता", "कितने बजे",
        ])
        asks_date = any(p in cmd for p in [
            "kya tareekh", "tareekh kya", "ki tareekh", "tareekh bata", "kya date", "date kya", "ki date", "date bata",
            "क्या तारीख", "तारीख क्या", "की तारीख", "तारीख बता", "क्या डेट", "डेट क्या", "की डेट", "डेट बता",
        ])
        asks_day = any(p in cmd for p in [
            "kaun sa din", "kya din", "din kya", "din bata",
            "कौन सा दिन", "क्या दिन", "दिन क्या", "दिन बता",
        ])

        if asks_time and not asks_date and not asks_day:
            if "बजे" in t_ctx["time"]:
                return f"अभी {t_ctx['time']} हैं।"
            return f"अभी {t_ctx['time']} हो रहे हैं।"

        if asks_date and asks_day:
            return f"आज {t_ctx['day']}, {t_ctx['date']} है।"

        if asks_date:
            return f"आज {t_ctx['date']} है।"

        if asks_day:
            return f"आज {t_ctx['day']} है।"

    return None


# =====================================================================
# 3. AUTO-DETECT ACTIVE GROQ MODEL
# =====================================================================
def get_candidate_models() -> list:
    if not groq_client:
        return []
    try:
        models_resp = groq_client.models.list()
        all_ids = [m.id for m in getattr(models_resp, "data", []) if getattr(m, "id", None)]
        skip_words = ("whisper", "guard", "tts", "embed", "safeguard", "orpheus", "vision", "compound", "qwq")
        chat_models = [mid for mid in all_ids if not any(w in mid.lower() for w in skip_words)]

        preferred_keywords = [
            "llama-3.3-70b",
            "llama-4",
            "llama-3.1-70b",
            "llama-3.1-8b",
            "70b",
            "qwen",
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
# 4. LIVE WEATHER TOOL (DEFAULT: BUDAUN, YA KOI BHI CITY)
# =====================================================================
WEATHER_CODES = {
    0: "बिल्कुल साफ़ आसमान",
    1: "ज़्यादातर साफ़ मौसम",
    2: "हल्के बादल",
    3: "घने बादल",
    45: "कोहरा",
    48: "घना कोहरा",
    51: "हल्की बूंदाबांदी",
    53: "बूंदाबांदी",
    55: "तेज़ बूंदाबांदी",
    61: "हल्की बारिश",
    63: "बारिश",
    65: "तेज़ बारिश",
    71: "हल्की बर्फ़",
    80: "बारिश की बौछार",
    81: "तेज़ बारिश की बौछार",
    95: "आंधी और बिजली के साथ बारिश",
}


def normalize_city(city: str) -> str:
    raw = (city or "").strip()
    low = raw.lower()
    if low in ["", "default", "local", "here", "current", "current location", "my city", "badaun", "budaun", "बदायूं"]:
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
            return json.dumps({"error": f"{target_city} शहर नहीं मिला।"}, ensure_ascii=False)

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
        cond = WEATHER_CODES.get(curr.get("weather_code"), "सामान्य मौसम")
        tom_cond = WEATHER_CODES.get(daily.get("weather_code", [0, 0])[1], "सामान्य मौसम")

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
# 5. SMART LIVE SEARCH TOOL (LOCAL NEWS + PANCHANG + GENERAL)
# =====================================================================
def search_web(query: str, city: str = ""):
    if not TAVILY_API_KEY:
        return json.dumps({"error": "TAVILY_API_KEY सर्वर पर सेट नहीं है।"}, ensure_ascii=False)

    clean_query = (query or "").strip()
    target_city = (city or "").strip()

    # Sirf tabhi Budaun jodein jab local news ya city ka zikr ho
    local_keywords = ("news", "khabar", "samachar", "खबर", "समाचार", "न्यूज़", "kya ho raha", "क्या हो रहा")
    is_local_news = any(k in clean_query.lower() for k in local_keywords)

    if target_city:
        norm_city = normalize_city(target_city)
        if norm_city.lower() not in clean_query.lower():
            search_query = f"{norm_city} Uttar Pradesh {clean_query}" if norm_city == DEFAULT_CITY else f"{norm_city} {clean_query}"
        else:
            search_query = clean_query
    elif is_local_news:
        search_query = f"{DEFAULT_CITY} Uttar Pradesh {clean_query}"
    else:
        search_query = clean_query

    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": search_query,
                "search_depth": "advanced",
                "include_answer": True,
                "max_results": 5,
            },
            timeout=12,
        ).json()

        results = []
        if res.get("answer"):
            results.append({"direct_answer": res["answer"]})
        for item in res.get("results", []):
            results.append({
                "title": item.get("title"),
                "snippet": item.get("content", "")[:400],
            })
        return json.dumps(results, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": f"Search failed: {str(e)}"})


# =====================================================================
# 6. SARA SMART AI BRAIN
# =====================================================================
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_live_weather",
            "description": "Kisi bhi shehar ka abhi ka live temperature, barish aur kal ka mausam batata hai. Agar user ne city nahi batayi toh 'Budaun' bhejein.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City ka naam, jaise Budaun, Bareilly, Agra, Meerut, Delhi. Default 'Budaun'.",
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
            "description": "Internet se live news, local khabar, vrat/ekadashi/festival ki exact date, ya koi bhi taaza jaankari nikalne ke liye.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Internet par search karne ke liye exact keywords",
                    },
                    "city": {
                        "type": "string",
                        "description": "Sirf tabhi city bhejein jab local news poochhi jaye (jaise Budaun, Agra). Panchang ya general sawal ke liye khaali '' chhodein.",
                    },
                },
                "required": ["query"],
            },
        },
    },
]


def clean_for_voice(text: str) -> str:
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bIST\b", "", text, flags=re.IGNORECASE)
    text = text.replace("भारतीय मानक समय", "")
    text = re.sub(r"(\d{1,2}:\d{2})\s*(?:AM|PM)\b", r"\1", text, flags=re.IGNORECASE)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*[cC](?![a-zA-Z])", r"\1 डिग्री सेल्सियस", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 परसेंट", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*km/h(?![a-zA-Z])", r"\1 किलोमीटर प्रति घंटा", text, flags=re.IGNORECASE)
    text = re.sub(r"[*#_`~]", "", text)
    text = re.sub(r"।+", "।\n", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join([line for line in lines if line])
    text = re.sub(r"(\d{1,3})\s*[,،]\s*(?=\d{1,3})", r"\1... ", text)
    return text.strip()


def is_long_form_request(text: str) -> bool:
    long_words = (
        "mantra", "मंत्र", "shloka", "श्लोक", "chalisa", "चालीसा", "aarti", "आरती",
        "ginti", "गिनती", "counting", "kahani", "कहानी", "story", "nibandh", "निबंध", "vistar", "विस्तार",
    )
    low = text.lower()
    return any(w in low for w in long_words)


def is_panchang_or_date_query(text: str) -> bool:
    panchang_words = (
        "ekadashi", "एकादशी", "purnima", "पूर्णिमा", "amavasya", "अमावस्या",
        "pradosh", "प्रदोष", "chaturthi", "चतुर्थी", "vrat", "व्रत",
        "tyohar", "त्योहार", "jayanti", "जयंती", "holi", "होली", "diwali", "दिवाली",
        "navratri", "नवरात्रि", "shivratri", "शिवरात्रि", "janmashtami", "जन्माष्टमी",
    )
    low = text.lower()
    return any(w in low for w in panchang_words)


def run_completion_with_model(model_name: str, base_messages: list, user_message: str, max_tokens: int) -> str:
    messages = list(base_messages)
    response = groq_client.chat.completions.create(
        model=model_name,
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
        temperature=0.3,
        max_tokens=max_tokens,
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
                    args.get("city", ""),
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
            temperature=0.3,
            max_tokens=max_tokens,
        )
        return final_res.choices[0].message.content or ""

    return msg.content or ""


def ask_ai(user_message: str) -> str:
    global CACHED_MODEL

    # 1. Pehle instant commands (chup / time / date / day) seedha Python se handle karein
    instant_reply = handle_instant_commands(user_message)
    if instant_reply:
        return instant_reply

    if not groq_client:
        return "सर्वर पर एपीआई की सेट नहीं है भाई।"

    t_ctx = get_hindi_time_context()

    # 2. Agar Ekadashi / Vrat / Festival poochha jaye toh pehle se exact Panchang search karein
    extra_search_context = ""
    if is_panchang_or_date_query(user_message):
        clean_q = re.sub(r"\b(sara|sarah|saraa|सारा)\b", "", user_message, flags=re.IGNORECASE).strip()
        panchang_data = search_web(f"{clean_q} {t_ctx['month_en']} {t_ctx['year']} Drik Panchang exact date", city="")
        extra_search_context = f"""

LIVE PANCHANG SEARCH DATA (Aaj ki tareekh {t_ctx['full_en_date']} ke baad ki exact tareekh is data se nikal kar sirf 1-2 line me batao, koi nibandh mat sunao):
{panchang_data}
"""

    system_prompt = f"""
{CUSTOM_RULES}

Current Live Context:
- Aaj ki exact tareekh: {t_ctx['date']} ({t_ctx['full_en_date']})
- Aaj ka din: {t_ctx['day']}
- Abhi ka time: {t_ctx['time']}
- Default Location: {DEFAULT_CITY}, {DEFAULT_STATE}, India
- Poora jawab hamesha देवनागरी (हिंदी लिपि) me likho aur streeling (female) bhasha hi use karo.
""".strip()

    base_messages = [{"role": "system", "content": system_prompt}]
    base_messages.extend(chat_history[-4:])
    base_messages.append({"role": "user", "content": user_message + extra_search_context})

    max_tokens = 850 if is_long_form_request(user_message) else 220
    candidates = [CACHED_MODEL] if CACHED_MODEL else get_candidate_models()
    last_error = ""

    for model_name in candidates:
        try:
            raw_reply = run_completion_with_model(model_name, base_messages, user_message, max_tokens)
            CACHED_MODEL = model_name
            reply = clean_for_voice(raw_reply or "माफ़ करना भाई, मैं समझ नहीं पाई।")

            chat_history.append({"role": "user", "content": user_message})
            chat_history.append({"role": "assistant", "content": reply})
            if len(chat_history) > 6:
                del chat_history[:-6]

            return reply
        except Exception as e:
            last_error = str(e)
            CACHED_MODEL = None
            retry_errors = ("404", "model_not_found", "decommissioned", "tool", "does not support")
            if any(err in last_error.lower() for err in retry_errors):
                continue
            break

    return f"सर्वर एरर आया है भाई: {last_error}"


# =====================================================================
# 7. SMART PACING & CRISP INDIAN VOICE (SWARA NEURAL)
# =====================================================================
def is_mantra_or_counting(text: str) -> bool:
    mantra_words = [
        "ॐ", "स्वाहा", "नमः", "गायत्री", "मंत्र", "श्लोक", "तत्सवितुर्वरेण्यं",
        "gayatri", "mantra", "swaha", "namah", "shloka", "om bhur",
        "एक, दो", "ग्यारह", "इक्कीस", "इकतीस", "इकतालीस",
    ]
    low_text = text.lower()
    if any(word in low_text for word in mantra_words):
        return True
    if len(re.findall(r"\d+", text)) >= 6:
        return True
    return False


async def _generate_edge_audio(text: str, filepath: str):
    rate = MANTRA_RATE if is_mantra_or_counting(text) else VOICE_RATE
    communicate = edge_tts.Communicate(text, VOICE_NAME, rate=rate, pitch="+0Hz")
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
# 8. API ROUTES
# =====================================================================
def extract_query():
    data = request.get_json(silent=True) or {}
    query = (
        data.get("text")
        or data.get("q")
        or data.get("prompt")
        or data.get("sawaal")
        or request.args.get("text")
        or request.args.get("q")
        or request.args.get("prompt")
        or request.form.get("text")
        or request.form.get("q")
        or request.form.get("prompt")
        or ""
    ).strip()

    query = re.sub(r"(?:^|\s)(sarah|saraa|सारा)(?=\s|$|[?.!,])", " Sara", query, flags=re.IGNORECASE)
    return query.strip()


@app.route("/", methods=["GET"])
def home():
    active = CACHED_MODEL or (get_candidate_models()[0] if groq_client else "No API Key")
    t_ctx = get_hindi_time_context()
    return jsonify({
        "status": "online",
        "assistant": ASSISTANT_NAME,
        "voice": VOICE_NAME,
        "rate": VOICE_RATE,
        "default_city": DEFAULT_CITY,
        "active_model": active,
        "time_hindi": t_ctx["time"],
        "date_hindi": t_ctx["date"],
        "day_hindi": t_ctx["day"],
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
