"""Local inference with a total process deadline and strict output validation."""
import json
import os
import requests

from core.ai_contract import AIRequest, MODELS, PROMPT_VERSION, messages, validate_decision, checked_extraction
from core.document_jobs import DocumentError, run_job

LLM_JOB_TIMEOUT = 120


def unavailable():
    return {"llm_status": "error", "llm_error": "Lokale KI-Auswertung derzeit nicht verfügbar."}


def run(config):
    config = {**config, "host": os.getenv("OLLAMA_HOST", "ollama"),
              "port": os.getenv("OLLAMA_PORT", "11434")}
    try:
        return run_job(json.dumps(config).encode(), mode="llm", timeout=LLM_JOB_TIMEOUT)
    except DocumentError:
        return unavailable()


def analyze(text):
    # Legacy private OCR callers never enable inference. Only the backend's
    # audited administrator configuration authorizes a separate /analyze job.
    return {"llm_status": "disabled"}


def bounded(session, url, payload=None):
    method = session.get if payload is None else session.post
    arguments = {} if payload is None else {"json": payload}
    with method(url, **arguments, stream=True, timeout=(3, 110), allow_redirects=False,
                headers={"Accept-Encoding": "identity"}) as response:
        if response.status_code != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError()
        body = bytearray()
        for chunk in response.iter_content(16384):
            body.extend(chunk)
            if len(body) > 128 * 1024:
                raise ValueError()
        return json.loads(body)


def inventory(session, url):
    data = bounded(session, url + "/api/tags")
    return [{"model": row["name"], "digest": row["digest"], "size": row["size"]}
            for row in data["models"] if row.get("name") in MODELS
            and not row.get("remote_host") and not row.get("remote_model")]


def analyze_in_worker(config):
    # Destination is operator configuration, never model output or invoice data.
    url = "http://" + config["host"] + ":" + config["port"]
    try:
        with requests.Session() as session:
            session.trust_env = False
            models = inventory(session, url)
            if config.get("task") == "status":
                return {"llm_status": "success", "models": models, "prompt_version": PROMPT_VERSION}
            request = AIRequest.model_validate({k: v for k, v in config.items() if k not in {"host", "port"}})
            if not any(m["model"] == request.model and m["digest"] == request.digest for m in models):
                raise ValueError()
            schema, chat = messages(request)
            raw = bounded(session, url + "/api/chat", {
                "model": request.model, "messages": chat, "format": schema,
                "think": False, "stream": False, "keep_alive": "5m",
                "options": {"temperature": 0, "seed": 42, "num_ctx": 16384,
                            "num_predict": 512 if request.task == "route" else 2048},
            })
            if raw.get("done") is not True or raw.get("done_reason") != "stop":
                raise ValueError()
            # No brace slicing or Markdown recovery: a malformed reply abstains.
            data = json.loads(raw["message"]["content"])
            result = (validate_decision(data, request) if request.task == "route"
                      else None)
            # A mutable tag must still identify the administrator-tested artifact.
            if not any(m["model"] == request.model and m["digest"] == request.digest
                       for m in inventory(session, url)):
                raise ValueError()
            checked = {'structured_data': result.model_dump()} if result else checked_extraction(data, request.text)
            return {"llm_status": "success", **checked,
                    "model": request.model, "digest": request.digest, "prompt_version": PROMPT_VERSION}
    except (requests.RequestException, ValueError, TypeError, AttributeError, KeyError):
        return unavailable()
