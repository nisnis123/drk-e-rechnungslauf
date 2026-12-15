"""Optional local inference; application settings, never document data, enable it."""
import hashlib
import json

from fastapi import HTTPException
from pydantic import Field

from core.ai_contract import AIRequest, Candidate, ModelName, PROMPT_VERSION, Strict, suspicious, validate_decision
from core.browser_sessions import utcnow
from core.config import settings
from core.document_client import document_request, process_document
from models.budget import Budget
from core.budget_year import available
from models.organizational_unit import OrganizationalUnit


class AISettings(Strict):
    extraction_enabled: bool = False
    assignment_enabled: bool = False
    model: ModelName = "qwen3.5:2b"
    digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    revision: str = "initial"

    @property
    def extraction_active(self) -> bool:
        return self.extraction_enabled and bool(self.digest)


def configuration(config):
    return AISettings.model_validate((config.organization or {}).get("local_ai", {}))


async def request(path, **payload):
    return await document_request(path, timeout=130, service_url=settings.AI_SERVICE_URL, json=payload)


async def extraction_available(ai: AISettings) -> bool:
    """Check only the model inventory, without sending any document information."""
    if not ai.extraction_active:
        return False
    try:
        status = await document_request('/status', timeout=3, service_url=settings.AI_SERVICE_URL, json={})
    except HTTPException:
        return False
    models = status.get('models')
    return (status.get('llm_status') == 'success' and status.get('prompt_version') == PROMPT_VERSION
            and isinstance(models, list) and any(
                isinstance(model, dict) and model.get('model') == ai.model and model.get('digest') == ai.digest
                for model in models))


def candidate_budgets(db):
    return (db.query(Budget).join(OrganizationalUnit).filter(
        OrganizationalUnit.is_archived.is_(False), available()).order_by(Budget.id))


def candidates(db, *, locked=False):
    query = candidate_budgets(db)
    if locked:
        query = query.with_for_update()
    return [Candidate(id=b.id, name=b.name or "Budget", description=b.description or "",
                      organization=b.org_unit.name) for b in query.limit(41)]


def fingerprint(values):
    return hashlib.sha256(json.dumps([v.model_dump() for v in values], sort_keys=True,
                                    ensure_ascii=False).encode()).hexdigest()


async def extract(text, config):
    ai = configuration(config)
    if not ai.extraction_active:
        return {"llm_status": "disabled"}
    if not text or len(text) > 12000 or suspicious(text):
        return {"llm_status": "skipped_input"}
    try:
        result = await request('/analyze', **AIRequest(task="extract", text=text, model=ai.model,
                                                   digest=ai.digest).model_dump())
        if (result.get('llm_status') != 'success' or result.get('digest') != ai.digest
                or result.get('model') != ai.model or result.get('prompt_version') != PROMPT_VERSION):
            raise ValueError()
        # Recompute from the bounded candidate, never trust worker check flags.
        candidate = result.get('iban_check', {}).get('candidate', result['structured_data'].get('iban'))
        from core.ai_contract import checked_extraction
        checked = checked_extraction({**result['structured_data'], 'iban': candidate}, text)
        result.update(checked)
        return result
    except (HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return {"llm_status": "error", "llm_error": "Lokale KI-Auswertung derzeit nicht verfügbar."}


async def classify(content, filename, metadata, ai, choices):
    """No database locks or financial writes while the local model runs."""
    trace = {"status": "unassigned", "model": ai.model, "digest": ai.digest,
             "prompt_version": PROMPT_VERSION, "configuration_revision": ai.revision,
             "candidates_sha256": fingerprint(choices), "input_sha256": hashlib.sha256(content).hexdigest(),
             "checked_at": utcnow().isoformat()}
    if not choices or len(choices) > 40:
        return {**trace, "status": "candidate_limit"}
    try:
        if metadata:
            # Use parsed invoice fields, never email bodies, bank data or links.
            selected = {key: value for key, value in metadata.items()
                        if key in {"lieferant_name", "kundennummer", "betreff", "notizen", "posten"}}
            text = json.dumps(selected, ensure_ascii=False)
        elif filename.lower().endswith('.pdf'):
            text = (await process_document(content, suffix='.pdf', ocr=True)).get('text', '')
        else:
            return {**trace, "status": "no_text"}
        if len(text) < 20 or len(text) > 12000 or suspicious(text):
            return {**trace, "status": "input_requires_review"}
        value = AIRequest(task="route", text=text, candidates=choices, model=ai.model, digest=ai.digest)
        result = await request('/analyze', **value.model_dump())
        if (result.get('llm_status') != 'success' or result.get('model') != ai.model
                or result.get('digest') != ai.digest or result.get('prompt_version') != PROMPT_VERSION):
            return {**trace, "status": "unavailable"}
        decision = validate_decision(result['structured_data'], value)
        return {**trace, "status": "suggested" if decision.budget_id else "uncertain",
                "decision": decision.model_dump()}
    except (HTTPException, ValueError, KeyError, TypeError):
        return {**trace, "status": "unavailable"}


def apply_classification(db, config, doc, trace):
    """Recheck settings and candidate purposes atomically before applying a result."""
    ai = configuration(config)
    result = dict(trace)
    if (not ai.assignment_enabled or ai.revision != trace.get('configuration_revision')
            or ai.digest != trace.get('digest') or ai.model != trace.get('model')
            or fingerprint(candidates(db, locked=True)) != trace.get('candidates_sha256')):
        result['status'] = 'configuration_changed'
    elif trace.get('status') == 'suggested':
        target = candidate_budgets(db).filter(Budget.id == trace['decision']['budget_id']).first()
        if target:
            doc.budget_id, doc.status = target.id, 'assigned'
            result['status'] = 'assigned'
        else:
            result['status'] = 'budget_unavailable'
    doc.extracted = {**(doc.extracted or {}), 'ai_assignment': result}
    return result
