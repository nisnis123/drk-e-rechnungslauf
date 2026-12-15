"""Administrator control of local-only, optional invoice assistance."""
from datetime import timedelta
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from api.provisioning_admin import admin, check_revision
from core.ai_contract import AIRequest, Candidate, MODELS, ModelName, PROMPT_VERSION, Strict
from core.browser_sessions import utcnow
from core.local_ai import configuration, AISettings, request as ai_request
from core.provisioning import security_event

router = APIRouter(prefix='/admin/local-ai', tags=['Lokale KI'])


class Mutation(Strict):
    revision: int = Field(ge=1)


class TestInput(Mutation):
    model: ModelName


class Update(TestInput):
    extraction_enabled: bool
    assignment_enabled: bool


def public(config):
    return {'revision': config.revision, 'settings': configuration(config).model_dump(),
            'models': list(MODELS), 'prompt_version': PROMPT_VERSION,
            'test': config.organization.get('local_ai_test')}


@router.get('')
def read(context=Depends(admin)):
    db, config, _ = context
    result = public(config)
    db.commit()
    return result


@router.post('/test')
async def test(value: TestInput, request: Request, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    config.organization = {**config.organization, 'local_ai_test': None}
    config.revision += 1
    revision = config.revision
    db.commit()
    # Only synthetic test data, including when administrators have no finance access.
    status = await ai_request('/status')
    selected = next((m for m in status.get('models', []) if m['model'] == value.model), None)
    if not selected:
        raise HTTPException(422, 'Das Modell ist nicht lokal verfügbar. Bitte zuerst die lokale KI installieren.')
    sample = AIRequest(task='route', model=value.model, digest=selected['digest'],
                       text='Rechnung: 10 Verbandkästen für den Sanitätsdienst, Einsatzmaterial für die Sanitätsdienste.',
                       candidates=[Candidate(id=11, name='Sanitätsdienst', description='Verbandkästen und Einsatzmaterial für Sanitätsdienste', organization='Bereitschaft'),
                                   Candidate(id=12, name='Jugendfreizeit', description='Ausflüge der Jugendgruppe', organization='Jugendrotkreuz')])
    result = await ai_request('/analyze', **sample.model_dump())
    if (result.get('llm_status') != 'success' or result.get('structured_data', {}).get('budget_id') != 11
            or result.get('digest') != selected['digest'] or result.get('prompt_version') != PROMPT_VERSION):
        raise HTTPException(422, 'Der lokale Modelltest war nicht erfolgreich. Die Funktion bleibt unverändert; Betrieb und Modell prüfen.')
    db, config, claims = admin(request, db)
    if config.revision != revision:
        raise HTTPException(409, 'Die Konfiguration wurde während des Tests geändert. Bitte erneut testen.')
    config.organization = {**config.organization, 'local_ai_test': {
        'model': value.model, 'digest': selected['digest'], 'prompt_version': PROMPT_VERSION,
        'tested_at': utcnow().isoformat(), 'expires_at': (utcnow() + timedelta(hours=24)).isoformat()}}
    config.revision += 1
    security_event(db, 'ai.tested', actor_id=claims['_user_id'], details=config.organization['local_ai_test'])
    db.commit()
    return public(config)


@router.put('')
def update(value: Update, context=Depends(admin)):
    db, config, claims = context
    check_revision(config, value)
    proof = config.organization.get('local_ai_test') or {}
    enabled = value.extraction_enabled or value.assignment_enabled
    if enabled and (proof.get('model') != value.model or proof.get('prompt_version') != PROMPT_VERSION
                    or proof.get('expires_at', '') < utcnow().isoformat()):
        raise HTTPException(409, 'Vor dem Aktivieren dieses Modells bitte den lokalen Funktionstest ausführen.')
    ai = AISettings(extraction_enabled=value.extraction_enabled, assignment_enabled=value.assignment_enabled,
                    model=value.model, digest=proof.get('digest') if proof.get('model') == value.model else None,
                    revision=str(uuid4()))
    config.organization = {**config.organization, 'local_ai': ai.model_dump()}
    config.revision += 1
    security_event(db, 'ai.updated', actor_id=claims['_user_id'], details=ai.model_dump())
    db.commit()
    return public(config)
