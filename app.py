import os
import re
import json
import asyncio
import tempfile
from datetime import datetime, timezone, timedelta
import requests
import edge_tts
from fastapi import FastAPI, Request, BackgroundTasks
from fastapi.responses import FileResponse, PlainTextResponse

app = FastAPI()

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")

chat_history = []

HINDI_NUMS = [
    "शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ",
    "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस",
    "बीस", "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस",
    "तीस", "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस",
    "चालीस", "इकतालीस", "बयालीस", "तैंतालीस", "चवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास",
    "पचास", "इक्यावन", "बावन", "तिरपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ",
    "साठ", "इकसठ", "बासठ", "तिरसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर",
    "सत्तर", "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छियत्तर", "सतहत्तर", "अठहत्तर", "उनासी",
    "अस्सी", "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सत्तासी", "अठासी", "नवासी",
    "नब्बे", "इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे"
]

def num_hi(n: int) -> str:
    if 0 <= n < 100:
        return HINDI_NUMS[n]
    return str(n)

def year_hi(year: int) -> str:
    if 2000 <= year < 2100:
        rem = year - 2000
        return "दो हज़ार" if rem == 0 else f"दो हज़ार {num_hi(rem)}"
    return str(year)

def get_ist_info():
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist)

    days_hi = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
    months_hi = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]

    day_name = days_hi[now.weekday()]
    date_word = num_hi(now.day)
    month_name = months_hi[now.month - 1]
    year_word = year_hi(now.year)

    hour24 = now.hour
    minute = now.minute

    if 4 <= hour24 < 12:
        period_hi = "सुबह"
    elif 12 <= hour24 < 16:
        period_hi = "दोपहर"
    elif 16 <= hour24 < 20:
        period_hi = "शाम"
    else:
        period_hi = "रात"

    hour12 = hour24 % 12 or 12
    hour_word = num_hi(hour12)

    if minute == 0:
        time_hi = f"{period_hi} के {hour_word} बजे"
    else:
        time_hi = f"{period_hi} के {hour_word} बजकर {num_hi(minute)} मिनट"

    hindi_str = f"आज {day_name}, {date_word} {month_name} {year_word} है और अभी {time_hi} हो रहे हैं"
    english_str = now.strftime("%A, %d %B %Y, %I:%M %p")
    return hindi_str, english_str, now.strftime("%d %B %Y")

def clean_text_for_tts(text: str) -> str:
    if not text:
        return "माफ़ कीजिए, मैं आपका सवाल ठीक से समझ नहीं पाई।"

    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    has_hindi = bool(re.search(r"[\u0900-\u097F]", text))

    if has_hindi:
        def replace_clock(match):
            h = int(match.group(1))
            m = int(match.group(2))
            if h > 12:
                h = h % 12 or 12
            if m == 0:
                return f"{num_hi(h)} बजे"
            return f"{num_hi(h)} बजकर {num_hi(m)} मिनट"

        text = re.sub(r"\b(\d{1,2}):(\d{2})\b", replace_clock, text)
        text = re.sub(r"\b(IST|AM|PM|am|pm)\b", "", text)
        text = text.replace("°C", " डिग्री सेल्सियस").replace("°", " डिग्री")
        text = text.replace("%", " प्रतिशत").replace("₹", " रुपये ")
    else:
        text = re.sub(r"\bIST\b", "", text)
        text = text.replace("°C", " degrees Celsius").replace("%", " percent").replace("₹", " rupees ")

    for ch in ["*", "#", "_", "`", '"', "[", "]", "(", ")", "{", "}", "•", "|", "~", ":"]:
        text = text.replace(ch, " ")

    text = re.sub(r"\s+", " ", text).strip()
    return text or "माफ़ कीजिए, एक बार फिर से पूछिए।"

def search_tavily(query: str) -> str:
    if not TAVILY_API_KEY:
        return "Live search key missing."
    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": query,
                "search_depth": "basic",
                "include_answer": True,
                "max_results": 3
            },
            timeout=15
        )
        data = res.json()
        parts = []
        if data.get("answer"):
            parts.append(f"Direct Answer: {data['answer']}")
        for r in data.get("results", []):
            title = r.get("title", "")
            content = r.get("content", "")
            if content:
                parts.append(f"{title}: {content}")
        return "\n".join(parts) if parts else "कोई ताज़ा जानकारी नहीं मिली।"
    except Exception as e:
        return f"Search error: {str(e)}"

def call_groq(messages, tools=None):
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": messages,
        "temperature": 0.4
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    res = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers=headers,
        json=payload,
        timeout=40
    )
    if res.status_code == 200:
        data = res.json()
        if data.get("choices"):
            return data["choices"][0]["message"]
    return None

def ask_veda(sawaal: str, custom_prompt: str = "") -> str:
    global chat_history

    if sawaal.lower().strip() in ["याददाश्त साफ करो", "चैट साफ करो", "reset memory", "clear memory"]:
        chat_history = []
        return "ठीक है, मैंने पिछली बातचीत की याददाश्त साफ़ कर दी है।"

    hindi_now, english_now, short_date = get_ist_info()

    base_prompt = custom_prompt.strip() if custom_prompt and custom_prompt.strip() else (
        "तुम वेदा हो, एक स्मार्ट AI वॉइस असिस्टेंट। हमेशा आम बोलचाल की स्वाभाविक भाषा में छोटा और सटीक जवाब दो।"
    )

    system_prompt = (
        f"{base_prompt} "
        f"अभी का सटीक भारतीय समय और तारीख (हिंदी में): {hindi_now}। "
        f"Current IST Date & Time (for English replies): {english_now}. "
        "समय या तारीख पूछने पर यूज़र की भाषा के अनुसार हमेशा शुद्ध शब्दों में जवाब दो, कभी भी अंक, कोलन, AM, PM या IST मत लिखो। "
        f"आज की तारीख {short_date} है। अगर कोई एकादशी, त्योहार, पंचांग, लाइव मौसम, क्रिकेट स्कोर, शेयर बाज़ार या ताज़ा खबर पूछे तो web_search टूल से लाइव जानकारी निकालकर एकदम सटीक और छोटा जवाब दो।"
    )

    tools = [
        {
            "type": "function",
            "function": {
                "name": "web_search",
                "description": f"Search live internet for current news, weather, festivals, Ekadashi dates, cricket scores, or real-time facts. Today is {short_date}.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Clear search query including city name or current month/year when needed"
                        }
                    },
                    "required": ["query"]
                }
            }
        }
    ]

    messages = [{"role": "system", "content": system_prompt}] + chat_history[-6:] + [{"role": "user", "content": sawaal}]

    try:
        msg = call_groq(messages, tools=tools)
        if not msg:
            msg = call_groq(messages)
        if not msg:
            return "माफ़ कीजिए, अभी सर्वर थोड़ा व्यस्त है, कृपया एक बार फिर से पूछें।"

        if msg.get("tool_calls"):
            messages.append(msg)
            for tc in msg["tool_calls"]:
                try:
                    args = json.loads(tc["function"]["arguments"])
                    query = args.get("query", sawaal)
                except Exception:
                    query = sawaal
                search_result = search_tavily(query)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": search_result
                })
            final_msg = call_groq(messages)
            raw_reply = (final_msg or {}).get("content", "")
        else:
            raw_reply = msg.get("content", "")

        reply_text = clean_text_for_tts(raw_reply)

        chat_history.append({"role": "user", "content": sawaal})
        chat_history.append({"role": "assistant", "content": reply_text})
        if len(chat_history) > 8:
            chat_history = chat_history[-8:]

        return reply_text
    except Exception:
        return "माफ़ कीजिए, अभी जवाब लाने में थोड़ी दिक्कत आ गई, कृपया एक बार फिर पूछें।"

def remove_file(path: str):
    if os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass

@app.get("/")
def home():
    return PlainTextResponse("Veda Live Server is Running!")

@app.post("/")
@app.post("/tts")
@app.post("/ask")
async def handle_request(request: Request, background_tasks: BackgroundTasks):
    try:
        body = await request.json()
    except Exception:
        body = {}

    voice = body.get("voice", "hi-IN-SwaraNeural")
    rate = body.get("rate", "+15%")
    custom_prompt = str(body.get("system_prompt", ""))

    if "sawaal" in body and str(body["sawaal"]).strip():
        reply_text = await asyncio.to_thread(ask_veda, str(body["sawaal"]).strip(), custom_prompt)
    else:
        reply_text = clean_text_for_tts(str(body.get("text", "सवाल समझ नहीं आया।")))

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    tmp_path = tmp.name
    tmp.close()

    communicate = edge_tts.Communicate(reply_text, voice, rate=rate)
    await communicate.save(tmp_path)

    background_tasks.add_task(remove_file, tmp_path)
    return FileResponse(tmp_path, media_type="audio/mpeg", filename="demo_tts.mp3")
