import os
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import agent

# Free models served by Ollama. Same instructions for all; only the model changes.
MODELS = [
    {"id": "qwen3:8b", "label": "Qwen3 8B", "note": "Alibaba. Best all-rounder here, and the one this project was tuned on."},
    {"id": "llama3.1:8b", "label": "Llama 3.1 8B", "note": "Meta. Solid instruction following and structured output."},
    {"id": "gemma3:4b", "label": "Gemma 3 4B", "note": "Google. Small and fast; may need a retry on complex briefs."},
    {"id": "mistral:7b", "label": "Mistral 7B", "note": "Mistral AI. Good English, weaker on long structured JSON."},
    {"id": "qwen3:4b", "label": "Qwen3 4B", "note": "Alibaba. Lighter Qwen for modest laptops."},
    {"id": "llama3.2:3b", "label": "Llama 3.2 3B", "note": "Meta. Very light; expect weaker room lists."},
]


def installed():
    try:
        import ollama
        return {m.model for m in ollama.Client().list().models}
    except Exception:
        return set()


app = FastAPI(title="Drafter")


class Chat(BaseModel):
    messages: list[dict]
    model: str | None = None


@app.get("/api/models")
def models():
    have = installed()
    return [{**m, "installed": m["id"] in have} for m in MODELS]


@app.post("/api/chat")
def chat(c: Chat):
    if len(c.messages) > 40 or sum(len(str(m.get("content", ""))) for m in c.messages) > 20000:
        raise HTTPException(400, "The conversation is too long. Start a new chat.")
    model = c.model if c.model in {m["id"] for m in MODELS} else None
    try:
        reply, designs = agent.run(c.messages, model)
    except Exception as e:
        raise HTTPException(500, f"{type(e).__name__}: {str(e)[:300]}")
    return {"reply": reply, "designs": designs}


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"), html=True), name="static")
