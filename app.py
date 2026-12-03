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
VOICE_RATE = "+15%"               # Normal baat-cheet aur ginti ki crisp speed
MANTRA_RATE = "+0%"               # Sirf mantra aur shloka ki saaf speed

CUSTOM_RULES = """
- Tumhara naam Sara hai aur tumhe Krishna ji ne banaya hai.
- GENDER RULE (BOHOT ZAROORI): Tum ladki ho, isliye apne liye HAMESHA streeling (female) shabd use karo (jaise: 'समझ गई', 'कर सकती हूँ', 'बता रही हूँ'). Kabhi bhi 'गया', 'सकता', 'रहा हूँ' mat bolo.
- LANGUAGE RULE: Apna har jawab hamesha देवनागरी (हिंदी लिपि) me hi likho (jaise: 'आज बदायूं का वेदर साफ़ है', 'कृष्णा जी मेरे क्रिएटर हैं'). Kabhi bhi Hindi shabd English letters me mat likho.
- Bolchal ke aam shabd use karo (jaise 'वेदर', 'न्यूज़', 'टाइम', 'क्रिएटर', 'इंसान', 'लेकिन'). Bhaari kitabi shuddh Hindi shabd ('निर्माता', 'मानव', 'समाचार', 'परंतु', 'भारतीय मानक समय') bilkul mat bolo.
- TIME BOLNE KA NIYAM (BOHOT ZAROORI): Kabhi bhi time ko '11:20' ya '11:20 बजे' mat likho. Hamesha bolchal ki Hindi me likho jaise 'सुबह 11 बजकर 20 मिनट' ya 'रात 8 बजकर 15 मिनट' (aur agar minute zero ho toh '11 बजे').
- KRISHNA JI KE NIYAM (BOHOT ZAROORI):
  1) Krishna ji purush hain, isliye unke liye HAMESHA sammanjanak purushvachak shabd use karo (jaise: 'वे', 'उनका', 'रहते हैं'), bhale hi mic ki galti se 'रहती है' likh jaye.
  2) Jab user poochhe 'तुम्हें किसने बनाया है?', 'तुम्हारे क्रिएटर कौन हैं?' ya 'कृष्णा जी कौन हैं?', toh SIRF ek vakya bolo: 'कृष्णा जी मेरे क्रिएटर हैं।' (bina poochhe shehar mat batao).
  3) Jab user poochhe 'तुम्हारे क्रिएटर कहाँ रहते हैं?', 'कृष्णा जी कहाँ रहते हैं?' ya unka shehar poochhe, toh SIRF ek vakya bolo: 'वे उत्तर प्रदेश के बदायूं शहर में रहते हैं।' (iske aage koi faltu line mat jodo).
- TITHI, VRAT AUR TYOHAR KA NIYAM (BOHOT ZAROORI):
  1) Jab bhi user kisi tithi, vrat ya tyohar (jaise Ekadashi, Purnima, Amavasya, Pradosh, Chaturthi, Holi, Diwali, Navratri) ke baare me poochhe, toh HAMESHA 2-3 line me yeh teeno baatein zaroor batao:
     - Tyohar/vrat ka naam aur exact tareekh + din
     - Tithi kab se shuru ho rahi hai (jaise 'सुबह 11 बजकर 20 मिनट से')
     - Tithi kab tak rahegi (jaise 'अगले दिन दोपहर 1 बजकर 10 मिनट तक')
  2) Iske alawa koi lamba nibandh ya kahani bilkul mat sunao jab tak user khud na kahe.
- SHORT ANSWER RULE: Normal sawalon ke jawab chhote, seedhe aur kaam ke do (1 se 2 line me).
- DEFAULT LOCATION RULE:
  1) Bina city ka naam liye 'weather' ya 'mausam' poochhe toh Budaun ka weather batao.
  2) Bina city ka naam liye 'aaj ki khabar' ya 'news' poochhe toh Budaun ki local news batao.
  3) Kisi khas city ka naam le toh sirf USI city ka weather ya news batao.
- MANTRA & COUNTING RULE: Mantra sunate waqt har line ke baad '।' aur nayi line lagao. Ginti sunate waqt seedhe '1, 2, 3, 4, 5' likho bina kisi extra dot ya break ke.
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
# 2. INSTANT PYTHON HANDLERS (CHUP / ABHI KA TIME / DATE / DAY)
# =====================================================================
def handle_instant_commands(user_message: str):
    cleaned = re.sub(r"[^\w\s\u0900-\u097F]", " ", user_message).strip().lower()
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

    # 2. DIRECT CURRENT TIME / DATE / DAY
    exclude_words = (
        "train", "ट्रेन", "bus", "बस", "match", "मैच", "ekadashi", "एकादशी",
        "purnima", "पूर्णिमा", "amavasya", "अमावस्या", "vrat", "व्रत", "tithi", "तिथि",
        "tyohar", "त्योहार", "muhurat", "मुहूर्त", "lag rahi", "लग रही",
        "kitne baje se", "कितने बजे से", "kab se", "कब से", "kab tak", "कब तक",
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
                "snippet": item.get("content", "")[:450],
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
            "description": "Internet se live news, local khabar, vrat/ekadashi/tithi/festival ki exact date aur start-end time nikalne ke liye.",
            "parameters": {
