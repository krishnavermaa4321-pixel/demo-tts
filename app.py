import os
import re
import glob
import time
import json
import uuid
import asyncio
import threading
from datetime import datetime, timezone, timedelta
import requests
from flask import Flask, request, jsonify, send_file
from groq import Groq
import edge_tts
from gtts import gTTS

app = Flask(__name__)
if hasattr(app, "json") and hasattr(app.json, "ensure_ascii"):
    app.json.ensure_ascii = False
else:
    app.config["JSON_AS_ASCII"] = False

# =====================================================================
# 1. BASIC SETTINGS
# =====================================================================
ASSISTANT_NAME = "Sara"
CREATOR_NAME = "Krishna"
DEFAULT_CITY = "Budaun"
DEFAULT_STATE = "Uttar Pradesh"
VOICE_NAME = "hi-IN-SwaraNeural"
VOICE_RATE = "+8%"

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "").strip()
groq_client = Groq(api_key=GROQ_API_KEY, timeout=25.0) if GROQ_API_KEY else None

_state_lock = threading.Lock()
chat_history = []
CACHED_MODEL = None
_model_list_cache = {"ts": 0.0, "models": []}

HINDI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HINDI_MONTHS = [
    "", "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
]


def get_live_time_info() -> dict:
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist)
    day_hi = HINDI_DAYS[now.weekday()]
    date_hi = f"{now.day} {HINDI_MONTHS[now.month]} {now.year}"

    h24 = now.hour
    if 5 <= h24 < 12:
        pahar = "सुबह"
    elif 12 <= h24 < 16:
        pahar = "दोपहर"
    elif 16 <= h24 < 20:
        pahar = "शाम"
    else:
        pahar = "रात"

    h12 = h24 % 12 or 12
    if now.minute == 0:
        time_hi = f"{pahar} के {h12} बजे"
    else:
        time_hi = f"{pahar} {h12} बजकर {now.minute} मिनट"

    return {
        "natural": f"आज {day_hi}, {date_hi} है और अभी {time_hi} हैं।",
        "en_date": now.strftime("%d %B %Y"),
    }


# =====================================================================
# 2. SMART AI MODEL SELECTOR (LLAMA PRIORITY + 10-MIN CACHE)
# =====================================================================
def get_best_models() -> list:
    fallback = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]
    if not groq_client:
        return []

    now = time.time()
    with _state_lock:
        if _model_list_cache["models"] and (now - _model_list_cache["ts"] < 600):
            return list(_model_list_cache["models"])

    try:
        models_resp = groq_client.models.list()
        all_ids = [m.id for m in getattr(models_resp, "data", []) if getattr(m, "id", None)]
        skip = (
            "whisper", "guard", "tts", "embed", "safeguard", "orpheus",
            "vision", "compound", "qwq", "qwen", "deepseek", "playai",
            "allam", "distil", "canary", "transcribe", "stt", "reasoning",
        )
        valid = [m for m in all_ids if not any(s in m.lower() for s in skip)]
        preferred = ["llama-3.3-70b", "llama-4", "llama-3.1-70b", "llama-3.1-8b", "llama"]
        ordered = []
        for p in preferred:
            for m in valid:
                if p in m.lower() and m not in ordered:
                    ordered.append(m)
        for m in valid:
            if m not in ordered:
                ordered.append(m)
        if ordered:
            with _state_lock:
                _model_list_cache["ts"] = now
                _model_list_cache["models"] = list(ordered)
            return ordered
    except Exception as e:
        print(f"Model list fetch failed: {e}", flush=True)

    return fallback


# =====================================================================
# 3. LIVE TOOLS (WEATHER + INTERNET SEARCH)
# =====================================================================
WEATHER_CODES = {
    0: "साफ़ आसमान",
    1: "ज़्यादातर साफ़ मौसम",
    2: "हल्के बादल",
    3: "घने बादल",
    45: "कोहरा",
    48: "घना कोहरा",
    51: "हल्की बूंदाबांदी",
    53: "बूंदाबांदी",
    55: "तेज़ बूंदाबांदी",
    56: "हल्की बर्फीली बूंदाबांदी",
    57: "तेज़ बर्फीली बूंदाबांदी",
    61: "हल्की बारिश",
    63: "बारिश",
    65: "तेज़ बारिश",
    66: "हल्की बर्फीली बारिश",
    67: "तेज़ बर्फीली बारिश",
    71: "हल्की बर्फ़बारी",
    73: "बर्फ़बारी",
    75: "तेज़ बर्फ़बारी",
    77: "हल्के बर्फ़ के कण",
    80: "हल्की बारिश की बौछार",
    81: "बारिश की बौछार",
    82: "तेज़ बारिश की बौछार",
    85: "बर्फ़ की बौछार",
    86: "तेज़ बर्फ़ की बौछार",
    95: "आंधी और बिजली के साथ बारिश",
    96: "ओले और आंधी के साथ बारिश",
    99: "तेज़ ओलावृष्टि और आंधी",
}


def get_live_weather(city: str = DEFAULT_CITY) -> str:
    target = (city or DEFAULT_CITY).strip()
    if target.lower() in {"", "default", "local", "here", "my city", "current", "current location", "badaun", "budaun", "बदायूं"}:
        target = DEFAULT_CITY
    try:
        geo_url = "https://geocoding-api.open-meteo.com/v1/search"
        geo_res = requests.get(
            geo_url,
            params={"name": target, "count": 1, "language": "en", "format": "json", "countryCode": "IN"},
            timeout=8,
        )
        geo_data = geo_res.json() if geo_res.ok else {}

        if not (isinstance(geo_data, dict) and geo_data.get("results")):
            geo_res = requests.get(
                geo_url,
                params={"name": target, "count": 1, "language": "en", "format": "json"},
                timeout=8,
            )
            geo_data = geo_res.json() if geo_res.ok else {}

        results = (geo_data.get("results") or []) if isinstance(geo_data, dict) else []
        if not results:
            return json.dumps({"error": f"{target} शहर नहीं मिला"}, ensure_ascii=False)

        place = results[0]
        w_res = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                "timezone": "Asia/Kolkata",
                "forecast_days": 2,
            },
            timeout=8,
        )
        if not w_res.ok:
            return json.dumps({"error": f"Weather API HTTP {w_res.status_code}"}, ensure_ascii=False)

        w = w_res.json()
        curr = (w.get("current") or {}) if isinstance(w, dict) else {}
        daily = (w.get("daily") or {}) if isinstance(w, dict) else {}

        max_list = daily.get("temperature_2m_max") or []
        min_list = daily.get("temperature_2m_min") or []
        rain_list = daily.get("precipitation_probability_max") or []
        wcode_list = daily.get("weather_code") or []

        city_label = ", ".join(filter(None, [place.get("name"), place.get("admin1")])) or target

        return json.dumps({
            "city": city_label,
            "current_temp_celsius": curr.get("temperature_2m"),
            "feels_like_celsius": curr.get("apparent_temperature"),
            "condition": WEATHER_CODES.get(curr.get("weather_code"), "सामान्य मौसम"),
            "humidity_percent": curr.get("relative_humidity_2m"),
            "wind_speed_kmh": curr.get("wind_speed_10m"),
            "today_max_celsius": max_list[0] if len(max_list) > 0 else None,
            "today_min_celsius": min_list[0] if len(min_list) > 0 else None,
            "today_rain_chance_percent": rain_list[0] if len(rain_list) > 0 else None,
            "tomorrow_max_celsius": max_list[1] if len(max_list) > 1 else None,
            "tomorrow_min_celsius": min_list[1] if len(min_list) > 1 else None,
            "tomorrow_rain_chance_percent": rain_list[1] if len(rain_list) > 1 else None,
            "tomorrow_condition": WEATHER_CODES.get(wcode_list[1], "सामान्य मौसम") if len(wcode_list) > 1 else None,
        }, ensure_ascii=False)
    except Exception as e:
        print(f"Weather error: {e}", flush=True)
        return json.dumps({"error": str(e)}, ensure_ascii=False)


def search_web(query: str) -> str:
    clean_query = (query or "").strip()
    if not clean_query:
        return json.dumps({"error": "Empty search query"}, ensure_ascii=False)
    if not TAVILY_API_KEY:
        return json.dumps({"error": "TAVILY_API_KEY सेट नहीं है।"}, ensure_ascii=False)
    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": clean_query,
                "include_answer": True,
                "max_results": 4,
            },
            timeout=12,
        )
        if not res.ok:
            return json.dumps({"error": f"Search API HTTP {res.status_code}"}, ensure_ascii=False)

        raw_payload = res.json()
        payload = raw_payload if isinstance(raw_payload, dict) else {}
        data = []
        if payload.get("answer"):
            data.append({"answer": payload["answer"]})
        for item in payload.get("results") or []:
            if isinstance(item, dict):
                data.append({
                    "title": item.get("title") or "",
                    "info": (item.get("content") or "")[:350],
                })
        return json.dumps(data, ensure_ascii=False)
    except Exception as e:
        print(f"Search error: {e}", flush=True)
        return json.dumps({"error": str(e)}, ensure_ascii=False)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_live_weather",
            "description": "Call this ONLY when the user explicitly asks about weather, mausam, temperature, rain, heat, or cold. Do NOT call it for date, time, or vague follow-up questions like 'kya hai aaj?'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name (default: 'Budaun' if user did not specify a city).",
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
            "description": "Call this for live news, local khabar, vrat/ekadashi/festival exact dates, sports scores, or current facts from the internet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Exact search query in English or Hindi.",
                    }
                },
                "required": ["query"],
            },
        },
    },
]


# =====================================================================
# 4. PURE AI BRAIN (NO HARDCODED IF/ELSE)
# =====================================================================
def clean_for_voice(text: str) -> str:
    text = text or ""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<think>[\s\S]*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\bIST\b", "", text, flags=re.IGNORECASE)
    text = text.replace("भारतीय मानक समय", "")
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*[cC](?![a-zA-Z])", r"\1 डिग्री सेल्सियस", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*[fF](?![a-zA-Z])", r"\1 डिग्री फ़ारेनहाइट", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°(?![a-zA-Z])", r"\1 डिग्री", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 परसेंट", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*km/h(?![a-zA-Z])", r"\1 किलोमीटर प्रति घंटा", text, flags=re.IGNORECASE)
    text = re.sub(r"[*#_`~]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def ask_ai(user_message: str) -> str:
    global CACHED_MODEL
    if not groq_client:
        return "सर्वर पर एपीआई की सेट नहीं है।"

    t_info = get_live_time_info()
    system_prompt = f"""
तुम सारा ({ASSISTANT_NAME}) हो—एक स्मार्ट, दोस्ताना और समझदार AI असिस्टेंट, जिसे {CREATOR_NAME} जी ने बनाया है।
अभी का लाइव समय और तारीख: {t_info['natural']} (अंग्रेजी तारीख: {t_info['en_date']})
यूज़र का डिफ़ॉल्ट शहर: बदायूं ({DEFAULT_CITY}, {DEFAULT_STATE})

कैसे बात करनी है:
1. बिल्कुल असली इंसान और अच्छे दोस्त की तरह नैचुरल हिंदी (देवनागरी लिपि) में बोलो। रोबोटिक मत बनो और किताब जैसे भारी शब्द मत इस्तेमाल करो।
2. अपने लिए हमेशा स्त्रीलिंग (female) शब्द इस्तेमाल करो (जैसे: बता रही हूँ, समझ गई, कर सकती हूँ)।
3. पिछली बातचीत का संदर्भ (context) समझो। अगर यूज़र कोई अधूरा सवाल पूछे (जैसे "क्या है आज?" या "फिर से बताओ"), तो पिछली बात से मतलब समझकर उसी का जवाब दो—बिना पूछे मौसम या कुछ और मत बताने लगो।
4. जवाब छोटा, सीधा और काम का दो (1-3 लाइन), जब तक यूज़र खुद विस्तार से, कहानी, मंत्र या गिनती न मांगे। व्रत/त्योहार की तारीख पूछे तो सिर्फ़ सटीक तारीख, दिन और नाम बताओ।
5. लाइव डेटा नियम: मौसम पूछने पर `get_live_weather` टूल चलाकर असली तापमान (डिग्री में), मौसम की हालत और ज़रूरी होने पर बारिश/कल का हाल बताओ—"मौसम सामान्य है" जैसा अंदाज़ा मत लगाओ। न्यूज़ या ताज़ा जानकारी पूछने पर `search_web` टूल इस्तेमाल करो (बिना शहर बताए लोकल न्यूज़ पूछे तो बदायूं की न्यूज़ खोजो)।
""".strip()

    with _state_lock:
        history_snapshot = list(chat_history[-8:])
        preferred_model = CACHED_MODEL

    all_models = get_best_models()
    if preferred_model and preferred_model in all_models:
        candidates = [preferred_model] + [m for m in all_models if m != preferred_model]
    else:
        candidates = all_models

    last_error = ""
    auth_error_keys = ("401", "invalid_api_key", "authentication")
    retry_keys = (
        "404", "429", "500", "502", "503", "rate_limit", "decommissioned",
        "model_not_found", "tool", "does not support", "over_capacity",
        "capacity", "failed_generation", "json_validate_failed", "json",
    )

    for model_name in candidates:
        try:
            messages = [{"role": "system", "content": system_prompt}]
            messages.extend(history_snapshot)
            messages.append({"role": "user", "content": user_message})

            res = groq_client.chat.completions.create(
                model=model_name,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                temperature=0.5,
                max_tokens=400,
            )
            if not res.choices:
                continue

            msg = res.choices[0].message

            if msg.tool_calls:
                messages.append({
                    "role": "assistant",
                    "content": msg.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments or "{}",
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                })
                for tc in msg.tool_calls:
                    try:
                        parsed_args = json.loads(tc.function.arguments or "{}")
                        args = parsed_args if isinstance(parsed_args, dict) else {}
                    except Exception:
                        args = {}

                    if tc.function.name == "get_live_weather":
                        tool_out = get_live_weather(args.get("city") or DEFAULT_CITY)
                    elif tc.function.name == "search_web":
                        tool_out = search_web(args.get("query") or user_message)
                    else:
                        tool_out = json.dumps({"error": "Unknown tool"}, ensure_ascii=False)

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": tool_out,
                    })

                final_res = groq_client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    temperature=0.5,
                    max_tokens=400,
                )
                raw_reply = (final_res.choices[0].message.content or "") if final_res.choices else ""
            else:
                raw_reply = msg.content or ""

            reply = clean_for_voice(raw_reply)
            if not reply:
                continue

            with _state_lock:
                CACHED_MODEL = model_name
                chat_history.append({"role": "user", "content": user_message})
                chat_history.append({"role": "assistant", "content": reply})
                if len(chat_history) > 10:
                    del chat_history[:-10]

            return reply
        except Exception as e:
            last_error = str(e)
            print(f"Model {model_name} failed: {last_error}", flush=True)
            with _state_lock:
                if CACHED_MODEL == model_name:
                    CACHED_MODEL = None

            err_low = last_error.lower()
            if any(k in err_low for k in auth_error_keys):
                return "सर्वर की एपीआई की गलत है, एक बार चेक कर लो।"
            if any(k in err_low for k in retry_keys):
                continue
            break

    print(f"All models failed. Last error: {last_error}", flush=True)
    return "अभी सर्वर में थोड़ी दिक्कत आ रही है, एक बार फिर से पूछना।"


# =====================================================================
# 5. VOICE ENGINE & ROUTES
# =====================================================================
def text_to_mp3(text: str) -> str:
    now = time.time()
    for f in glob.glob("/tmp/sara_*.mp3"):
        try:
            if now - os.path.getmtime(f) > 300:
                os.remove(f)
        except Exception:
            pass

    safe_text = (text or "").strip()
    if not re.search(r"[a-zA-Z0-9\u0900-\u097F]", safe_text):
        safe_text = "माफ़ करना, मैं ठीक से समझ नहीं पाई।"

    filepath = f"/tmp/sara_{uuid.uuid4().hex}.mp3"
    try:
        async def _gen():
            await edge_tts.Communicate(safe_text, VOICE_NAME, rate=VOICE_RATE).save(filepath)

        asyncio.run(_gen())
        if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
            return filepath
    except Exception as e:
        print(f"edge_tts failed, using gTTS fallback: {e}", flush=True)

    gTTS(text=safe_text, lang="hi", slow=False).save(filepath)
    return filepath


def extract_query() -> str:
    raw_json = request.get_json(silent=True)
    data = raw_json if isinstance(raw_json, dict) else {}

    query = (
        data.get("text") or data.get("q") or data.get("prompt") or data.get("sawaal")
        or request.args.get("text") or request.args.get("q") or request.args.get("prompt") or request.args.get("sawaal")
        or request.form.get("text") or request.form.get("q") or request.form.get("prompt") or request.form.get("sawaal")
        or ""
    )

    if not query and "text/plain" in (request.content_type or "").lower():
        query = request.get_data(as_text=True) or ""

    return str(query).strip()


@app.route("/", methods=["GET"])
def home():
    with _state_lock:
        active = CACHED_MODEL or "auto"
    return jsonify({
        "status": "online",
        "assistant": ASSISTANT_NAME,
        "model": active,
        "has_groq_key": bool(GROQ_API_KEY),
        "has_search_key": bool(TAVILY_API_KEY),
        "time": get_live_time_info()["natural"],
    })


@app.route("/chat", methods=["GET", "POST"])
def chat():
    q = extract_query()
    if not q:
        return jsonify({"error": "Koi sawal nahi mila"}), 400
    reply = ask_ai(q)
    with _state_lock:
        active = CACHED_MODEL
    return jsonify({"reply": reply, "model": active})


@app.route("/tts", methods=["GET", "POST"])
def tts_route():
    q = extract_query()
    if not q:
        return jsonify({"error": "Koi sawal nahi mila"}), 400
    mp3 = text_to_mp3(ask_ai(q))
    return send_file(mp3, mimetype="audio/mpeg", as_attachment=False, download_name="reply.mp3")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
