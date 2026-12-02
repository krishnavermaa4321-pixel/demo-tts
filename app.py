from fastapi import FastAPI
from fastapi.responses import Response
from pydantic import BaseModel
import edge_tts

app = FastAPI()

class TTSRequest(BaseModel):
    text: str
    voice: str = "hi-IN-MadhurNeural"

@app.get("/")
def home():
    return {"status": "Demo TTS chal raha hai"}

@app.post("/tts")
async def generate_tts(req: TTSRequest):
    communicate = edge_tts.Communicate(req.text, req.voice)
    audio_data = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_data += chunk["data"]
    return Response(content=audio_data, media_type="audio/mpeg")
