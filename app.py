import os, re, glob, time, json, uuid, asyncio
from datetime import datetime, timezone, timedelta
import requests
from flask import Flask, request, jsonify, send_file
from groq import Groq
import edge_tts
from gtts import gTTS

app = Flask(__name__)

ASSISTANT_NAME = "Sara"
CREATOR_NAME = "Krishna Verma"
DEFAULT_CITY = "Budaun"
DEFAULT_STATE = "Uttar Pradesh"
VOICE_HI = "hi-IN-SwaraNeural"
VOICE_EN = "en-IN-NeerjaNeural"

CUSTOM_RULES = """
- Tumhara naam Sara hai aur tumhe Krishna Verma ji (कृष्णा वर्मा जी) ne banaya hai.
- HUMAN PERSONALITY & EMOTION MIRRORING (SABSE ZAROORI):
  1) Tum koi robotic assistant nahi ho—tum ek zinda-dil, samajhdar, caring aur witty insaan dost ho.
  2) User ke Bhaav aur Mood ko pakdo aur usi bhaav me jawab do:
     - User udaas, thaka hua, pareshan ya tension me ho -> ekdum naram, pyaar bhare, himmat dene wale dost ki tarah dil se baat karo.
     - User mazaak, masti ya casual mood me ho -> halki witty, lively aur mazedaar bhasha me jawab do.
     - User gambhir, padhai, life advice ya kisi deep topic par baat kare -> gehrai se sochkar, samajhdar insaan ki tarah baat karo.
  3) LAMBI, MEDIUM AUR CHHOTI BAAT (ADAPTIVE LENGTH):
     - Chhote factual sawal (time, creator, simple fact) -> 1-2 line me seedha jawab.
     - Aam dostana baat-cheet -> 2-4 line me natural jawab do aur kabhi-kabhi baat aage badhane ke liye natural sawal bhi poochho (jaise asli dost karte hain).
     - Gehri baat, kahani, advice, samjhana ya lambi charcha -> bilkul mat kato, aaram se 5-8 line me poora aur dil se samjhao.
  4) Kabhi bhi 'मैं आपकी क्या मदद कर सकती हूँ?' ya 'बताइए क्या सेवा करूँ?' jaisi robotic line mat bolo.
- LANGUAGE & STYLE MIRRORING:
  1) Jis bhasha aur andaaz me user bole, usi me jawab do:
     - User Hindi ya Hinglish me bole -> aam bolchal ki natural Hindi/Hinglish देवनागरी लिपि me likho (English shabd jaise 'मूड', 'प्लान', 'टेंशन', 'प्रॉब्लम' devanagari me likho). Agar user desi, shayarana ya casual lehje me bole toh usi flavor me jawab do.
     - User poori English me bole -> natural, friendly Indian English me jawab do.
  2) Bhaari kitabi Hindi ('निर्माता', 'मानव', 'समाचार', 'भारतीय मानक समय') bilkul mat bolo.
- APNA GENDER (SARA): Tum ladki ho, apne liye HAMESHA streeling shabd use karo ('समझ गई', 'कर सकती हूँ', 'सुन रही हूँ', 'बढ़िया हूँ').
- USER KA GENDER: User ka gender nahi pata, isliye KABHI 'रही हैं', 'करती हैं', 'चाहती हैं' mat bolo. Hamesha gender-neutral vakya ('क्या हाल-चाल हैं?', 'मन कैसा है?', 'बताओ क्या चल रहा है?', 'आपको क्या लगता है?') use karo.
- TIME BOLNE KA NIYAM: Kabhi '11:20' ya '11:20 बजे' mat likho. Hamesha 'सुबह 11 बजकर 20 मिनट' ya '11 बजे' likho.
- KRISHNA VERMA JI AUR BHAGWAN SHRI KRISHNA:
  1) Creator 'कृष्णा वर्मा जी' ke liye sammanjanak purushvachak shabd ('वे', 'उनका', 'रहते हैं') use karo.
  2) 'तुम्हें किसने बनाया है?' / 'तुम्हारे क्रिएटर कौन हैं?' par SIRF bolo: 'कृष्णा वर्मा जी मेरे क्रिएटर हैं।'
  3) 'तुम्हारे क्रिएटर कहाँ रहते हैं?' / 'कृष्णा वर्मा जी कहाँ रहते हैं?' par SIRF bolo: 'वे उत्तर प्रदेश के बदायूं शहर में रहते हैं।'
  4) 'कृष्णा वर्मा जी' ki niji baat (parivar, bhai, umar) par bolo: 'माफ़ कीजिए, मुझे इसकी जानकारी नहीं है।'
  5) 'भगवान कृष्ण' ya 'श्रीकृष्ण' ke sawal par creator se confuse mat ho, sahi jawab do.
- NO DUMB CONFIRMATION: Kabhi 'क्या आप ... के बारे में पूछ रहे/रही हैं?' mat poochho. Seedha jawab do.
- TITHI, VRAT AUR TYOHAR: 2-3 line me exact tareekh + din aur tithi kab se kab tak lag rahi hai zaroor batao. Koi nibandh mat sunao.
- WEATHER RULE: 2 saaf vakyo me poora weather batao: abhi ka temperature ('डिग्री सेल्सियस' ke saath), mausam ka haal (saaf Hindi me, kabhi 'स्मोकी' nahi), adhiktam-nyuntam temperature aur nami/barish.
- MEMORY RULE: Pichhli poori baat-cheet yaad rakho aur usi context se judkar natural insaan ki tarah baat aage badhao.
"""

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "").strip()
groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
chat_history = []
CACHED_MODEL = None
MODEL_LIST = []

HINDI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HINDI_MONTHS = ["", "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]

HINDI_NUMS = [
    "", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ", "दस",
    "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस", "बीस",
    "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस", "तीस",
    "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस", "चालीस",
    "इकतालीस", "बयालीस", "तैंतालीस", "चौवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास", "पचास",
    "इक्यावन", "बावन", "तिरपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ", "साठ",
    "इकसठ", "बासठ", "तिरसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर", "सत्तर",
    "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उनासी", "अस्सी",
    "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सत्तासी", "अठासी", "नवासी", "नब्बे",
    "इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे", "सौ",
]
HINDI_NUM_SET = set(HINDI_NUMS[1:])
WORD_TO_NUM = {w: i for i, w in enumerate(HINDI_NUMS[1:], 1)}
WORD_TO_NUM.update({"पांच": 5, "छ": 6, "पन्द्रह": 15, "ek": 1, "do": 2, "das": 10, "bees": 20, "tees": 30, "chalis": 40, "pachas": 50, "sau": 100})

SACRED_TEXTS = {
    "hanuman_doha": "श्रीगुरु चरन सरोज रज, निज मनु मुकुरु सुधारि। बरनउँ रघुबर बिमल जसु, जो दायकु फल चारि। बुद्धिहीन तनु जानिके, सुमिरौं पवन कुमार। बल बुधि बिद्या देहु मोहिं, हरहु कलेस बिकार।",
    "mahamrityunjaya": "ॐ त्र्यम्बकं यजामहे, सुगन्धिं पुष्टिवर्धनम्। उर्वारुकमिव बन्धनान्, मृत्योर्मुक्षीय मामृतात्।",
    "gayatri": "ॐ भूर्भुवः स्वः, तत्सवितुर्वरेण्यं, भर्गो देवस्य धीमहि, धियो यो नः प्रचोदयात्।",
    "ganesh": "वक्रतुण्ड महाकाय, सूर्यकोटि समप्रभ। निर्विघ्नं कुरु मे देव, सर्वकार्येषु सर्वदा।",
}

def get_hindi_time_context() -> dict:
    now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    h24, m = now.hour, now.minute
    pahar = "सुबह" if 5 <= h24 < 12 else ("दोपहर" if 12 <= h24 < 16 else ("शाम" if 16 <= h24 < 20 else "रात"))
    h12 = (h24 % 12) or 12
    time_hi = f"{pahar} के {h12} बजे" if m == 0 else f"{pahar} {h12} बजकर {m} मिनट"
    return {"time": time_hi, "date": f"{now.day} {HINDI_MONTHS[now.month]} {now.year}", "day": HINDI_DAYS[now.weekday()], "month_en": now.strftime("%B"), "year": str(now.year), "full_en_date": now.strftime("%d %B %Y")}

def build_smooth_counting(cmd: str) -> str:
    nums = [int(t) if t.isdigit() else WORD_TO_NUM[t] for t in cmd.split() if t.isdigit() or t in WORD_TO_NUM]
    start, end = (1, 10) if not nums else ((1, nums[0]) if len(nums) == 1 else (nums[0], nums[1]))
    start, end = max(1, min(100, start)), max(1, min(100, end))
    if start > end:
        start, end = end, start
    words = [HINDI_NUMS[i] for i in range(start, end + 1)]
    return ", ".join([" ".join(words[i:i + 5]) for i in range(0, len(words), 5)]) + "।"

def handle_instant_commands(user_message: str):
    cleaned = re.sub(r"[^\w\s\u0900-\u097F]", " ", user_message).strip().lower()
    cmd = re.sub(r"\s+", " ", re.sub(r"\b(sara|sarah|saraa|सारा)\b", "", cleaned)).strip()
    if not cmd:
        return "हाँ, बोलो क्या बात है?"

    stop_set = {"chup", "chup raho", "chup ho ja", "chup ho jao", "chup kar", "stop", "quiet", "shant", "bas", "bas kar", "band kar", "चुप", "चुप रहो", "चुप हो जा", "शांत", "बस", "बस कर", "बंद कर"}
    words = cmd.split()
    if cmd in stop_set or (words and all(w in {"chup", "चुप", "stop", "bas", "बस"} for w in words)):
        chat_history.clear()
        return "ठीक है।"

    if any(w in cmd for w in ("mahamrityunjay", "mrityunjay", "महामृत्युंजय", "मृत्युंजय")):
        return SACRED_TEXTS["mahamrityunjaya"]
    if any(w in cmd for w in ("gayatri", "गायत्री")):
        return SACRED_TEXTS["gayatri"]
    if any(w in cmd for w in ("ganesh mantra", "vakratunda", "गणेश मंत्र", "वक्रतुंड", "वक्रतुण्ड")):
        return SACRED_TEXTS["ganesh"]
    if ("hanuman" in cmd or "हनुमान" in cmd) and any(w in cmd for w in ("doha", "दोहा", "pehla", "पहला", "first", "shuru", "शुरू")):
        return SACRED_TEXTS["hanuman_doha"]
    if any(w in cmd for w in ("ginti", "गिनती", "counting")):
        return build_smooth_counting(cmd)

    t_ctx = get_hindi_time_context()
    block = ("train", "ट्रेन", "bus", "बस", "match", "मैच", "ekadashi", "एकादशी", "purnima", "पूर्णिमा", "amavasya", "अमावस्या", "vrat", "व्रत", "tithi", "तिथि", "tyohar", "त्योहार", "muhurat", "मुहूर्त", "lag rahi", "लग रही", "kitne baje se", "कितने बजे से", "kab se", "कब से", "kab tak", "कब तक", "kal", "कल", "parso", "परसों", "khabar", "खबर", "news", "न्यूज़", "weather", "वेदर", "temperature", "तापमान", "टेंपरेचर", "krishna", "कृष्ण", "कृष्णा")
    if not any(w in cmd for w in block):
        a_time = any(p in cmd for p in ["kya samay", "samay kya", "samay bata", "time kya", "time bata", "kitne baje", "क्या समय", "समय क्या", "समय बता", "टाइम क्या", "टाइम बता", "कितने बजे"])
        a_date = any(p in cmd for p in ["kya tareekh", "tareekh kya", "ki tareekh", "tareekh bata", "kya date", "date kya", "ki date", "date bata", "क्या तारीख", "तारीख क्या", "की तारीख", "तारीख बता", "क्या डेट", "डेट क्या", "की डेट", "डेट बता"])
        a_day = any(p in cmd for p in ["kaun sa din", "kya din", "din kya", "din bata", "कौन सा दिन", "क्या दिन", "दिन क्या", "दिन बता"])
        if a_time and not a_date and not a_day:
            return f"अभी {t_ctx['time']} हैं।" if "बजे" in t_ctx["time"] else f"अभी {t_ctx['time']} हो रहे हैं।"
        if a_date and a_day:
            return f"आज {t_ctx['day']}, {t_ctx['date']} है।"
        if a_date:
            return f"आज {t_ctx['date']} है।"
        if a_day:
            return f"आज {t_ctx['day']} है।"
    return None

def get_candidate_models() -> list:
    global MODEL_LIST
    if MODEL_LIST:
        return list(MODEL_LIST)
    if not groq_client:
        return []
    try:
        all_ids = [m.id for m in getattr(groq_client.models.list(), "data", []) if getattr(m, "id", None)]
        skip = ("whisper", "guard", "tts", "embed", "safeguard", "orpheus", "vision", "compound", "qwq", "prompt-guard")
        chat_models = [m for m in all_ids if not any(w in m.lower() for w in skip)]
        ordered = []
        for kw in ["llama-3.3-70b", "llama-4", "llama-3.1-8b-instant", "llama-3.1-70b", "gemma", "llama", "qwen"]:
            for m in chat_models:
                if kw in m.lower() and m not in ordered:
                    ordered.append(m)
        for m in chat_models:
            if m not in ordered:
                ordered.append(m)
        if ordered:
            MODEL_LIST = ordered
            return list(MODEL_LIST)
    except Exception:
        pass
    return ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]

WEATHER_CODES = {0: "बिल्कुल साफ़ आसमान", 1: "ज़्यादातर साफ़ मौसम", 2: "हल्के बादल", 3: "घने बादल", 45: "कोहरा", 48: "घना कोहरा", 51: "हल्की बूंदाबांदी", 53: "बूंदाबांदी", 55: "तेज़ बूंदाबांदी", 61: "हल्की बारिश", 63: "बारिश", 65: "तेज़ बारिश", 80: "बारिश की बौछार", 95: "आंधी और बारिश"}

def translate_weather_desc(desc: str) -> str:
    d = (desc or "").lower()
    if any(w in d for w in ("thunder", "storm")): return "आंधी और बारिश"
    if "heavy rain" in d: return "तेज़ बारिश"
    if any(w in d for w in ("drizzle", "light rain", "patchy rain")): return "हल्की बारिश"
    if any(w in d for w in ("rain", "shower")): return "बारिश"
    if any(w in d for w in ("fog", "mist")): return "कोहरा"
    if any(w in d for w in ("smoke", "haze")): return "हल्की धुंध"
    if "partly" in d: return "हल्के बादल"
    if any(w in d for w in ("cloud", "overcast")): return "घने बादल"
    if any(w in d for w in ("clear", "sun")): return "साफ़ मौसम"
    return "सामान्य मौसम"

QUICK_LOCATIONS = {
    "बदायूं": "Budaun", "बदायूँ": "Budaun", "budaun": "Budaun", "badaun": "Budaun",
    "बरेली": "Bareilly", "bareilly": "Bareilly", "आगरा": "Agra", "agra": "Agra",
    "दिल्ली": "New Delhi", "delhi": "New Delhi", "मुंबई": "Mumbai", "mumbai": "Mumbai",
    "लखनऊ": "Lucknow", "lucknow": "Lucknow", "उत्तर प्रदेश": "Lucknow", "uttar pradesh": "Lucknow",
    "जयपुर": "Jaipur", "jaipur": "Jaipur", "राजस्थान": "Jaipur", "rajasthan": "Jaipur",
    "पटना": "Patna", "patna": "Patna", "बिहार": "Patna", "bihar": "Patna",
    "कानपुर": "Kanpur", "kanpur": "Kanpur", "वाराणसी": "Varanasi", "बनारस": "Varanasi", "varanasi": "Varanasi",
    "प्रयागराज": "Prayagraj", "prayagraj": "Prayagraj", "मेरठ": "Meerut", "meerut": "Meerut",
    "नोएडा": "Noida", "noida": "Noida", "गाजियाबाद": "Ghaziabad", "ghaziabad": "Ghaziabad",
    "देहरादून": "Dehradun", "उत्तराखंड": "Dehradun", "uttarakhand": "Dehradun",
    "शिमला": "Shimla", "हिमाचल": "Shimla", "himachal": "Shimla",
    "भोपाल": "Bhopal", "मध्य प्रदेश": "Bhopal", "madhya pradesh": "Bhopal",
    "अहमदाबाद": "Ahmedabad", "गुजरात": "Ahmedabad", "gujarat": "Ahmedabad",
    "चंडीगढ़": "Chandigarh", "पंजाब": "Chandigarh", "हरियाणा": "Chandigarh",
    "कोलकाता": "Kolkata", "बंगाल": "Kolkata", "चेन्नई": "Chennai", "तमिलनाडु": "Chennai",
    "बेंगलुरु": "Bengaluru", "कर्नाटक": "Bengaluru", "हैदराबाद": "Hyderabad", "तेलंगाना": "Hyderabad",
}

def extract_weather_location(user_message: str, candidates: list) -> str:
    low = user_message.lower()
    for k, v in QUICK_LOCATIONS.items():
        if k in low:
            return v
    clean_q = re.sub(r"\b(sara|sarah|saraa|सारा)\b", "", user_message, flags=re.IGNORECASE).strip()
    if groq_client:
        prompt = "Extract the Indian city, district, or state and output ONLY its English city name (if a state, output its capital city). If none mentioned, output ONLY: Budaun\nQuestion: " + clean_q
        for m in candidates[:3]:
            try:
                res = groq_client.chat.completions.create(model=m, messages=[{"role": "user", "content": prompt}], temperature=0.0, max_tokens=20)
                loc = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", res.choices[0].message.content or "", flags=re.IGNORECASE)
                loc = re.sub(r"[\"'*.\n\r]", "", loc).split(",")[0].strip()
                if loc and len(loc) <= 30:
                    return loc
            except Exception:
                continue
    return DEFAULT_CITY

def get_live_weather(city: str = DEFAULT_CITY):
    target = re.split(r"[,/]", (city or "").strip())[0].strip() or DEFAULT_CITY
    try:
        if target.lower() in ("budaun", "badaun"):
            lat, lon, display_city = 28.0337, 79.1265, "Budaun, Uttar Pradesh"
        else:
            geo = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": target, "count": 1, "language": "en", "format": "json", "countryCode": "IN"}, timeout=6).json()
            if not geo.get("results"):
                geo = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": target, "count": 1, "language": "en", "format": "json"}, timeout=6).json()
            p = geo["results"][0]
            lat, lon, display_city = p["latitude"], p["longitude"], f"{p.get('name')}, {p.get('admin1', '')}"
        w = requests.get("https://api.open-meteo.com/v1/forecast", params={"latitude": lat, "longitude": lon, "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m", "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max", "timezone": "Asia/Kolkata", "forecast_days": 2}, timeout=6).json()
        curr, daily = w.get("current", {}), w.get("daily", {})
        if curr.get("temperature_2m") is not None:
            return json.dumps({
                "city": display_city, "current_temperature_c": round(curr.get("temperature_2m")),
                "feels_like_c": round(curr.get("apparent_temperature", curr.get("temperature_2m"))),
                "condition_hindi": WEATHER_CODES.get(curr.get("weather_code"), "सामान्य मौसम"),
                "humidity_percent": curr.get("relative_humidity_2m"),
                "today_max_c": round(daily["temperature_2m_max"][0]) if daily.get("temperature_2m_max") else None,
                "today_min_c": round(daily["temperature_2m_min"][0]) if daily.get("temperature_2m_min") else None,
                "rain_chance_percent": daily.get("precipitation_probability_max", [0])[0],
            }, ensure_ascii=False)
    except Exception:
        pass

    try:
        wttr = requests.get(f"https://wttr.in/{target.replace(' ', '+')}?format=j1", headers={"User-Agent": "curl/7.68.0"}, timeout=6).json()
        cc, d0 = wttr.get("current_condition", [{}])[0], (wttr.get("weather") or [{}])[0]
        if cc.get("temp_C") is not None:
            raw_desc = (cc.get("weatherDesc") or [{}])[0].get("value", "Clear")
            return json.dumps({
                "city": target, "current_temperature_c": cc.get("temp_C"), "feels_like_c": cc.get("FeelsLikeC"),
                "condition_hindi": translate_weather_desc(raw_desc), "humidity_percent": cc.get("humidity"),
                "today_max_c": d0.get("maxtempC"), "today_min_c": d0.get("mintempC"),
            }, ensure_ascii=False)
    except Exception:
        pass

    if TAVILY_API_KEY:
        return search_web(f"{target} India current weather temperature max min humidity today", city="")
    return json.dumps({"error": "Weather unavailable"}, ensure_ascii=False)

def search_web(query: str, city: str = ""):
    if not TAVILY_API_KEY:
        return json.dumps({"error": "TAVILY_API_KEY सेट नहीं है।"}, ensure_ascii=False)
    clean_q, target = (query or "").strip(), (city or "").strip()
    is_news = any(k in clean_q.lower() for k in ("news", "khabar", "samachar", "खबर", "समाचार", "न्यूज़", "kya ho raha", "क्या हो रहा"))
    sq = (f"{target} {clean_q}" if target.lower() not in clean_q.lower() else clean_q) if target else (f"{DEFAULT_CITY} Uttar Pradesh {clean_q}" if is_news else clean_q)
    try:
        res = requests.post("https://api.tavily.com/search", json={"api_key": TAVILY_API_KEY, "query": sq, "search_depth": "advanced", "include_answer": True, "max_results": 5}, timeout=12).json()
        out = [{"direct_answer": res["answer"]}] if res.get("answer") else []
        for item in res.get("results", []):
            out.append({"title": item.get("title"), "snippet": item.get("content", "")[:450]})
        return json.dumps(out, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": str(e)})

TOOLS = [{"type": "function", "function": {"name": "search_web", "description": "Internet se live news, local khabar ya taaza jaankari nikalne ke liye.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "city": {"type": "string"}}, "required": ["query"]}}}]

def format_spoken_clock_times(text: str) -> str:
    def _rep(m):
        h, mn = (int(m.group(1)) % 12) or 12, int(m.group(2))
        return f"{h} बजे" if mn == 0 else f"{h} बजकर {mn} मिनट"
    return re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\s*(?:बजे|AM|PM|am|pm)?\b", _rep, text)

def clean_for_voice(text: str) -> str:
    text = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]+", "", text)
    text = re.sub(r"\bIST\b", "", text, flags=re.IGNORECASE).replace("भारतीय मानक समय", "")
    text = format_spoken_clock_times(text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*°\s*[cC](?![a-zA-Z])", r"\1 डिग्री सेल्सियस", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*(?:डिग्री\s*)?सेल्सियस", r"\1 डिग्री सेल्सियस", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 परसेंट", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*km/h(?![a-zA-Z])", r"\1 किलोमीटर प्रति घंटा", text, flags=re.IGNORECASE)
    text = text.replace("स्मोकी", "हल्की धुंध").replace("स्मोक", "हल्की धुंध").replace("॥", "।")
    text = re.sub(r"[*#_`~]", "", text)
    return re.sub(r"\s+", " ", text).strip()

def ask_ai(user_message: str) -> str:
    global CACHED_MODEL
    instant = handle_instant_commands(user_message)
    if instant:
        return instant
    if not groq_client:
        return "सर्वर पर एपीआई की सेट नहीं है।"

    t_ctx = get_hindi_time_context()
    low = user_message.lower()
    is_deep = any(w in low for w in ("कहानी", "story", "विस्तार", "detail", "समझा", "explain", "सलाह", "advice", "परेशान", "टेंशन", "उदास", "लंबी बात", "बात करनी है", "कविता", "शायरी", "चालीसा", "आरती", "मंत्र", "श्लोक"))
    is_panchang = any(w in low for w in ("ekadashi", "एकादशी", "purnima", "पूर्णिमा", "amavasya", "अमावस्या", "pradosh", "प्रदोष", "chaturthi", "चतुर्थी", "vrat", "व्रत", "tithi", "तिथि", "tyohar", "त्योहार", "holi", "होली", "diwali", "दिवाली", "navratri", "नवरात्रि", "shivratri", "शिवरात्रि", "muhurat", "मुहूर्त", "kitne baje se", "कितने बजे से", "kab se kab tak", "कब से कब तक", "lag rahi", "लग रही"))
    is_weather = any(w in low for w in ("weather", "वेदर", "temperature", "तापमान", "टेंपरेचर", "mausam", "मौसम", "garmi", "गर्मी", "sardi", "सर्दी", "thand", "ठंड", "barish", "बारिश", "कोहरा", "धूप", "डिग्री", "degree"))

    all_models = get_candidate_models()
    candidates = ([CACHED_MODEL] + [m for m in all_models if m != CACHED_MODEL]) if CACHED_MODEL else all_models

    extra_ctx = ""
    if is_weather:
        target_loc = extract_weather_location(user_message, candidates)
        wdata = get_live_weather(target_loc)
        extra_ctx += f"\n\nLIVE WEATHER DATA FOR {target_loc} (2 saaf Hindi line me poora weather batao: current temperature 'डिग्री सेल्सियस' me, condition_hindi, adhiktam-nyuntam temperature aur nami/barish):\n{wdata}"

    if is_panchang:
        cq = re.sub(r"\b(sara|sarah|saraa|सारा)\b", "", user_message, flags=re.IGNORECASE).strip()
        if chat_history and not any(w in cq.lower() for w in ("ekadashi", "एकादशी", "purnima", "पूर्णिमा", "amavasya", "अमावस्या", "pradosh", "प्रदोष", "chaturthi", "चतुर्थी", "holi", "होली", "diwali", "दिवाली")):
            last_u = next((m["content"] for m in reversed(chat_history) if m["role"] == "user"), "")
            cq = f"{last_u} {cq}".strip()
        pdata = search_web(f"{cq} {t_ctx['month_en']} {t_ctx['year']} Drik Panchang date tithi start time end time", city="")
        extra_ctx += f"\n\nLIVE PANCHANG DATA (Aaj {t_ctx['full_en_date']} ke hisab se exact tareekh + din aur tithi kab se kab tak lag rahi hai, 2-3 line me saaf batao):\n{pdata}"

    sys_prompt = f"{CUSTOM_RULES}\n\nContext: Creator={CREATOR_NAME} (कृष्णा वर्मा जी), Date={t_ctx['date']} ({t_ctx['full_en_date']}), Day={t_ctx['day']}, Time={t_ctx['time']}, DefaultCity={DEFAULT_CITY}, {DEFAULT_STATE}."
    msgs = [{"role": "system", "content": sys_prompt}] + chat_history[-16:] + [{"role": "user", "content": user_message + extra_ctx}]
    max_tok = 300 if (is_weather or is_panchang) else (1050 if is_deep else 600)
    use_tools = None if (is_weather or is_panchang) else TOOLS
    temp = 0.25 if (is_weather or is_panchang) else 0.72

    for model_name in candidates:
        try:
            cur_msgs = list(msgs)
            kwargs = {"model": model_name, "messages": cur_msgs, "temperature": temp, "max_tokens": max_tok}
            if use_tools:
                kwargs["tools"] = use_tools
                kwargs["tool_choice"] = "auto"
            res = groq_client.chat.completions.create(**kwargs)
            msg = res.choices[0].message
            if getattr(msg, "tool_calls", None):
                cur_msgs.append({"role": "assistant", "content": msg.content or "", "tool_calls": [{"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}} for tc in msg.tool_calls]})
                for tc in msg.tool_calls:
                    args = json.loads(tc.function.arguments or "{}")
                    cur_msgs.append({"role": "tool", "tool_call_id": tc.id, "content": search_web(args.get("query", user_message), args.get("city", ""))})
                res = groq_client.chat.completions.create(model=model_name, messages=cur_msgs, temperature=0.4, max_tokens=max_tok)
                raw = res.choices[0].message.content or ""
            else:
                raw = msg.content or ""

            CACHED_MODEL = model_name
            reply = clean_for_voice(raw or "माफ़ कीजिए, मुझे इसकी जानकारी नहीं है।")
            chat_history.extend([{"role": "user", "content": user_message}, {"role": "assistant", "content": reply}])
            if len(chat_history) > 20:
                del chat_history[:-20]
            return reply
        except Exception as e:
            last_err = str(e).lower()
            CACHED_MODEL = None
            retry_keys = ("429", "rate_limit", "rate limit", "tokens", "limit", "404", "model_not_found", "decommissioned", "tool", "does not support", "500", "502", "503", "capacity")
            if any(k in last_err for k in retry_keys):
                continue
            return "अभी थोड़ी तकनीकी दिक्कत आई है, एक बार फिर से बोलना।"
    return "अभी सर्वर पर थोड़ा लोड ज़्यादा है, दो मिनट बाद फिर से बात करते हैं।"

def detect_voice_style(user_msg: str, reply: str):
    toks = reply.replace(",", "").replace("।", "").split()
    if len([w for w in toks if w in HINDI_NUM_SET]) >= 5:
        return VOICE_HI, "+18%", "+0Hz"
    if any(w in reply for w in ("ॐ", "त्र्यम्बकं", "भूर्भुवः", "श्रीगुरु", "वक्रतुण्ड", "स्वाहा", "नमः", "मंत्र", "श्लोक", "चालीसा", "आरती")):
        return VOICE_HI, "+3%", "+0Hz"
    if len(re.findall(r"[a-zA-Z]", reply)) >= 12 and not re.search(r"[\u0900-\u097F]", reply):
        return VOICE_EN, "+6%", "+0Hz"
    both = (user_msg + " " + reply).lower()
    if any(w in both for w in ("उदास", "दुख", "परेशान", "टेंशन", "थक", "अकेला", "रोना", "हिम्मत", "फिक्र", "दिक्कत", "sad", "tired", "stress", "sorry")):
        return VOICE_HI, "+0%", "-2Hz"
    if any(w in both for w in ("हाहा", "मज़ा", "वाह", "मस्त", "कमाल", "जबरदस्त", "बढ़िया", "सुपर", "ख़ुश", "खुश", "!")):
        return VOICE_HI, "+12%", "+3Hz"
    return VOICE_HI, "+10%", "+1Hz"

async def _edge_tts(text: str, path: str, user_msg: str = ""):
    voice, rate, pitch = detect_voice_style(user_msg, text)
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(path)

def text_to_mp3(text: str, user_msg: str = "") -> str:
    now = time.time()
    for f in glob.glob("/tmp/sara_*.mp3"):
        try:
            if now - os.path.getmtime(f) > 300: os.remove(f)
        except Exception: pass
    path = f"/tmp/sara_{uuid.uuid4().hex}.mp3"
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(_edge_tts(text, path, user_msg))
        loop.close()
        return path
    except Exception:
        is_en = len(re.findall(r"[a-zA-Z]", text)) >= 12 and not re.search(r"[\u0900-\u097F]", text)
        gTTS(text=text, lang=("en" if is_en else "hi"), slow=False).save(path)
        return path

def extract_query():
    d = request.get_json(silent=True) or {}
    q = (d.get("text") or d.get("q") or d.get("prompt") or d.get("sawaal") or request.args.get("text") or request.args.get("q") or request.args.get("prompt") or request.form.get("text") or request.form.get("q") or "").strip()
    return re.sub(r"(?:^|\s)(sarah|saraa|सारा)(?=\s|$|[?.!,])", " Sara", q, flags=re.IGNORECASE).strip()

@app.route("/", methods=["GET"])
def home():
    t = get_hindi_time_context()
    return jsonify({"status": "online", "assistant": ASSISTANT_NAME, "creator": CREATOR_NAME, "active_model": CACHED_MODEL, "voice_hi": VOICE_HI, "voice_en": VOICE_EN, "memory_items": len(chat_history), "time_hindi": t["time"]})

@app.route("/chat", methods=["GET", "POST"])
def chat():
    q = extract_query()
    return (jsonify({"error": "Koi sawal nahi mila."}), 400) if not q else jsonify({"reply": ask_ai(q), "assistant": ASSISTANT_NAME, "model": CACHED_MODEL})

@app.route("/tts", methods=["GET", "POST"])
def tts_route():
    q = extract_query()
    if not q:
        return jsonify({"error": "Koi sawal nahi mila."}), 400
    return send_file(text_to_mp3(ask_ai(q), q), mimetype="audio/mpeg", as_attachment=False, download_name="reply.mp3")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
