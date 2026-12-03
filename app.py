import os
import re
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
# 1. APNE AI KE NIYAM (YAHAN SE JAB CHAHO RULES CHANGE KARO)
# =====================================================================
ASSISTANT_NAME = "Veda"
CREATOR_NAME = "Krishna"
DEFAULT_CITY = "Budaun"
DEFAULT_STATE = "Uttar Pradesh, India"
VOICE_GENDER = "female"  # "female" (Swara Hindi) ya "male" (Madhur Hindi)

CUSTOM_RULES = """
- Tumhara naam Veda hai aur tumhe Krishna ne banaya hai.
- Hamesha natural, saaf aur friendly Hindi / Hinglish me baat karo, jaise ek samajhdar dost baat karta hai.
- Jawab chhote, seedhe aur kaam ke rakho (2 se 4 line me), kyunki tum ek voice sound box ho.
- Kabhi bhi purani memory se andaza (guess) mat lagao. Mausam ke liye hamesha get_live_weather tool aur taaza khabar/facts ke liye search_web tool use karo.
- Agar user bina city ka naam liye mausam poochhe, toh hamesha Budaun ka mausam batao.
"""
# =====================================================================

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None

# Pichhli baatein yaad rakhne ke liye memory (last 8 messages)
chat_history = []


def get_indian_time_str():
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist)
    return now.strftime("%A, %d %B %Y, %I:%M %p IST")


# =====================================================================
# 2. LIVE WEATHER TOOL (100% FREE & EXACT METEOROLOGICAL DATA)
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


def get_live_weather(city: str = DEFAULT_CITY):
    target_city = (city or DEFAULT_CITY).strip()
    try:
        geo_url = "https://geocoding-api.open-meteo.com/v1/search"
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
# 3. LIVE INTERNET SEARCH TOOL (TAVILY)
# =====================================================================
def search_web(query: str):
    if not TAVILY_API_KEY:
        return json.dumps({"error": "TAVILY_API_KEY server par set nahi hai."})
    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": query,
                "search_depth": "basic",
                "include_answer": True,
                "max_results": 3,
            },
            timeout=10,
        ).json()

        results = []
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
# 4. SMART AI BRAIN (GROQ LLAMA-3.3-70B + FUNCTION CALLING)
# =====================================================================
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_live_weather",
            "description": "Kisi bhi shehar ka abhi ka live temperature, barish aur kal ka mausam batata hai. Agar user ne city nahi batayi toh Budaun use karein.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City ka naam, jaise Budaun, Delhi, Bareilly, Mumbai. Default Budaun rakhein.",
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
            "description": "Live news, cricket score, exam dates, market price ya kisi bhi current event ki jankari internet se nikalne ke liye.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Internet par search karne ke liye exact keywords",
                    }
                },
                "required": ["query"],
            },
        },
    },
]


def clean_for_voice(text: str) -> str:
    # Speaker me * ya # jaisi symbols bolne se rokne ke liye
    text = re.sub(r"[*#_`~]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def ask_ai(user_message: str) -> str:
    if not groq_client:
        return "Server par GROQ_API_KEY set nahi hai bhai."

    system_prompt = f"""
{CUSTOM_RULES}

Current Live Context:
- Abhi ka exact time aur tareekh: {get_indian_time_str()}
- User ki Default Location: {DEFAULT_CITY}, {DEFAULT_STATE}
- Agar user bina kisi city ka naam liye mausam ya temperature poochhe, toh hamesha '{DEFAULT_CITY}' ka weather check karo.
- Jawab me markdown symbols (*, #, -) bilkul mat lagao, seedhe bolne layak vakya likho.
""".strip()

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(chat_history[-8:])
    messages.append({"role": "user", "content": user_message})

    try:
        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            temperature=0.4,
            max_tokens=300,
        )

        msg = response.choices[0].message

        if msg.tool_calls:
            messages.append(msg)
            for tool_call in msg.tool_calls:
                fn_name = tool_call.function.name
                args = json.loads(tool_call.function.arguments or "{}")

                if fn_name == "get_live_weather":
                    tool_result = get_live_weather(args.get("city", DEFAULT_CITY))
                elif fn_name == "search_web":
                    tool_result = search_web(args.get("query", user_message))
                else:
                    tool_result = json.dumps({"error": "Unknown tool"})

                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": tool_result,
                })

            final_res = groq_client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=messages,
                temperature=0.4,
                max_tokens=300,
            )
            reply = final_res.choices[0].message.content
        else:
            reply = msg.content

        reply = clean_for_voice(reply or "Maaf karna bhai, main samajh nahi paya.")

        chat_history.append({"role": "user", "content": user_message})
        chat_history.append({"role": "assistant", "content": reply})
        if len(chat_history) > 12:
            del chat_history[:-12]

        return reply
    except Exception as e:
        return f"Server error aaya hai bhai: {str(e)}"


# =====================================================================
# 5. NATURAL HUMAN-LIKE VOICE GENERATOR (EDGE-TTS + GTTS FALLBACK)
# =====================================================================
async def _generate_edge_audio(text: str, filepath: str):
    voice = "hi-IN-SwaraNeural" if VOICE_GENDER == "female" else "hi-IN-MadhurNeural"
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(filepath)


def text_to_mp3(text: str) -> str:
    filepath = f"/tmp/veda_{uuid.uuid4().hex}.mp3"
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
# 6. API ROUTES (PHONE AUR ESP32-S3 SOUND BOX DONO KE LIYE)
# =====================================================================
def extract_query():
    data = request.get_json(silent=True) or {}
    return (
        data.get("text")
        or data.get("q")
        or data.get("prompt")
        or request.args.get("text")
        or request.args.get("q")
        or request.args.get("prompt")
        or ""
    ).strip()


@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "status": "online",
        "assistant": ASSISTANT_NAME,
        "default_city": DEFAULT_CITY,
        "time_ist": get_indian_time_str(),
    })


@app.route("/chat", methods=["GET", "POST"])
def chat():
    user_text = extract_query()
    if not user_text:
        return jsonify({"error": "Koi sawal nahi mila."}), 400
    reply = ask_ai(user_text)
    return jsonify({"reply": reply, "city": DEFAULT_CITY})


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
