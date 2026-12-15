"""Private AI gateway, separate capacity from original-document validation."""
from fastapi import FastAPI
from core.ai_contract import AIRequest
from core.request_limits import RequestLimits
from ocrmypdf.llm import run

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(RequestLimits, json_limit=96000, concurrency=1, timeout=10)


@app.post('/status')
def status():
    return run({"task": "status"})


@app.post('/analyze')
def analyze(value: AIRequest):
    return run(value.model_dump())


@app.get('/')
def health():
    return {"status": "ok"}
