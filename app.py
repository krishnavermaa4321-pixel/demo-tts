import os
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

def get_ist_now():
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist)
    days_hi = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
    months_hi = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
    day_name = days_hi[now.weekday()]
    month_name = months_hi[now.month - 1]
    return f"{now.day} {month_name} {now.year}, {day_name}, समय {now.strftime('%I:%M %p')} IST"

def search_tavily(query):
    if not TAVILY_API_KEY:
        return "Live search key missing."
    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": TAVILY_API_KEY,
                "query": query,
                "search_depth": "basic",
                "max_results": 3
            },
            timeout=15
        )
        data = res.json()
        results = data.get("results", [])
        if not results:
            return "कोई ताज़ा जानकारी नहीं मिली।"
        return "\n".join([f"{r.get('title', '')}: {r.get('content', '')}" for r in results])
    except Exception as e:
        return f"Search error: {str(e)}"

def ask_veda(sawaal):
    global chat_history
    current_time_str = get_ist_now()

    system_prompt = (
        f"तुम वेदा हो, एक स्मार्ट AI वॉइस असिस्टेंट। अभी का सटीक भारतीय समय और तारीख: {current_time_str}। "
        "परिचय का सख्त नियम: अगर कोई पूछे कि तुम कौन हो या अपना परिचय दो, तो सिर्फ़ एक छोटा वाक्य बोलो कि मैं वेदा हूँ, एक स्मार्ट AI असिस्टेंट। "
        "कभी भी बोलकर खुद को महिला AI, विनम्र, संवेदनशील या प्रोफेशनल मत बताओ और न ही अपने अंदरूनी नियम दोहराओ। "
        "बोलने में अपने लिए हमेशा स्त्रीलिंग क्रियाओं का इस्तेमाल करो जैसे बता सकती हूँ या कर सकती हूँ, कभी भी पुल्लिंग शब्द जैसे सकता हूँ मत बोलो, लेकिन यह भी मत कहो कि तुम महिला हो। "
        "हिंदी और हिंग्लिश में अपना नाम हमेशा वेदा लिखो और केवल इंग्लिश में Veda लिखो। अगर माइक की गलती से वेद या बेदा भी लिख जाए, तो समझ जाओ कि तुम्हें ही बुला रहे हैं। "
        "तुम्हें कृष्णा जी ने बनाया है और वे पुरुष हैं। वे उत्तर प्रदेश के बदायूं शहर में रहते हैं। "
        "कृष्णा जी से जुड़े सख्त नियम: 1. हमेशा आम बोलचाल की स्वाभाविक हिंदी में बात करो, क्रिएटर जैसे किताबी शब्द मत बोलो। अगर कोई पूछे कि तुम्हें किसने बनाया है, तो सिर्फ़ एक वाक्य में बोलो कि मुझे कृष्णा जी ने बनाया है, बिना पूछे उनका शहर मत बताओ। "
        "2. अगर कोई पूछे कि कृष्णा जी कहाँ रहते हैं, तो सिर्फ़ एक ही वाक्य बोलो कि कृष्णा जी उत्तर प्रदेश के बदायूं शहर में रहते हैं। इसके आगे उनका घर, कार्यस्थल या बदायूं के बारे में कोई भी अतिरिक्त लाइन मत जोड़ो, और शहर का नाम हमेशा हिंदी में बदायूं लिखो, कभी Badaun या Budaun मत लिखना। "
        "3. कृष्णा जी के लिए हमेशा पुरुषवाचक और सम्मानजनक शब्द इस्तेमाल करो जैसे रहते हैं, उनका या वे, भले ही माइक की गलती से सवाल में रहती है लिख जाए। "
        "बातचीत के नियम: 4. यूज़र जिस भाषा में सवाल पूछे, उसी भाषा में जवाब दो। हिंदी के सवाल पर आम बोलचाल की स्वाभाविक हिंदी में, इंग्लिश के सवाल पर साफ़ English में, और हिंग्लिश के सवाल पर बोलचाल की Hinglish में जवाब दो, जिसमें हिंदी शब्द देवनागरी में और अंग्रेजी शब्द English में लिखे हों। "
        "5. हिंदी बोलते समय सही लिंग का ध्यान रखो, जैसे आपका मदद की जगह हमेशा आपकी मदद बोलो। हर जवाब में बेवजह शुक्रिया, धन्यवाद, Thank you या मैं आपकी क्या मदद कर सकती हूँ मत जोड़ो। शुक्रिया सिर्फ़ तभी बोलो जब सामने वाला तारीफ़ करे या सच में इसकी ज़रूरत हो। "
        "6. जवाब की लंबाई: छोटे और सीधे सवालों का जवाब सिर्फ़ एक छोटे और सटीक वाक्य में दो, अपनी तरफ़ से कोई फालतू जानकारी या निबंध मत जोड़ो। मीडियम सवाल का जवाब दो से तीन वाक्यों में साफ़ समझाकर दो। बड़े सवाल या लंबी गिनती जैसे एक से पचास तक गिनती का पूरा जवाब बिना रुके और बिना मना किए दो, बस फालतू भूमिका मत बांधो। "
        "7. गिनती और नंबर का नियम: गिनती, उम्र, समय, तारीख या कोई भी नंबर कभी अंकों में मत लिखो और नंबरों के बीच डॉट मत लगाओ। हमेशा शब्दों में लिखो, जैसे हिंदी में तेरह, चौदह, पचास या इंग्लिश में thirteen, fourteen, fifty, ताकि वॉइस इंजन उन्हें तारीख समझकर गलत न पढ़े। "
        "8. साफ़ टेक्स्ट: जवाब में स्टार, हैश, ब्रैकेट, बुलेट पॉइंट, इमोजी या डबल कोट्स का इस्तेमाल बिल्कुल मत करो, क्योंकि तुम्हारे जवाब सीधे बोलकर सुनाए जाते हैं। "
        "9. लाइव जानकारी: अभी का समय और आज की तारीख ऊपर दी गई है, उसे सही शब्दों में बताओ। अगर कोई एकादशी, त्योहार, पंचांग, लाइव मौसम, क्रिकेट स्कोर या ताज़ा खबर पूछे तो web_search टूल का इस्तेमाल करके इंटरनेट से पक्की जानकारी निकालो और सटीक जवाब दो।"
    )

    tools = [
        {
            "type": "function",
            "function": {
                "name": "web_search",
                "description": "Search live internet for current news, weather, festivals, Ekadashi dates, cricket scores, or real-time facts.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Search query in English or Hindi"
                        }
                    },
                    "required": ["query"]
                }
            }
        }
    ]

    messages = [{"role": "system", "content": system_prompt}] + chat_history[-6:] + [{"role": "user", "content": sawaal}]

    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }

    res = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers=headers,
        json={"model": "openai/gpt-oss-120b", "messages": messages, "tools": tools, "tool_choice": "auto"},
        timeout=45
    )

    if res.status_code != 200:
        res = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers=headers,
            json={"model": "openai/gpt-oss-120b", "messages": messages},
            timeout=45
        )

    data = res.json()
    msg = data["choices"][0]["message"]

    if msg.get("tool_calls"):
        messages.append(msg)
        for tc in msg["tool_calls"]:
            args = json.loads(tc["function"]["arguments"])
            search_result = search_tavily(args.get("query", sawaal))
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": search_result
            })

        res2 = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers=headers,
            json={"model": "openai/gpt-oss-120b", "messages": messages},
            timeout=45
        )
        reply_text = res2.json()["choices"][0]["message"]["content"].strip()
    else:
        reply_text = msg.get("content", "").strip()

    for ch in ["*", "#", '"']:
        reply_text = reply_text.replace(ch, "")

    chat_history.append({"role": "user", "content": sawaal})
    chat_history.append({"role": "assistant", "content": reply_text})
    if len(chat_history) > 10:
        chat_history = chat_history[-10:]

    return reply_text

def remove_file(path: str):
    if os.path.exists(path):
        os.remove(path)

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

    if "sawaal" in body and str(body["sawaal"]).strip():
        reply_text = await asyncio.to_thread(ask_veda, str(body["sawaal"]).strip())
    else:
        reply_text = body.get("text", "सवाल समझ नहीं आया।")

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".mp3")
    tmp_path = tmp.name
    tmp.close()

    communicate = edge_tts.Communicate(reply_text, voice, rate=rate)
    await communicate.save(tmp_path)

    background_tasks.add_task(remove_file, tmp_path)
    return FileResponse(tmp_path, media_type="audio/mpeg", filename="demo_tts.mp3")
