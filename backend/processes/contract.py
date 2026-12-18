"""A bounded process language, with mandatory financial controls outside editing."""
from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator
from processes.standard import standard_document
from processes.fields import IncomingField
from processes.thresholds import Thresholds, DEFAULT_THRESHOLDS, DEFAULT_WAIVER_LIMIT, document_thresholds

BRANCHES = {b['key'] for b in standard_document()['branches']}
REQUIRED = {b['key']: [s['id'] for s in b['steps']] for b in standard_document()['branches']}
RELATIONS = {'creator': 'Rechnungsersteller', 'budget_owner': 'Budgetverantwortung',
             'elected_owner': 'Verantwortung im übergeordneten Wahlamt'}
POLICY = {'version': 3, 'incoming_independent_review': 'budget_and_treasury',
          'leadership_information_eur_from': '500.00', 'leadership_approval_eur_above': '1000.00',
          'outgoing_elected_eur': 'direct', 'outgoing_elected_information': 'existing_parent',
          'outgoing_treasury_eur': 'direct', 'non_eur_outgoing': 'always'}


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Step(Strict):
    id: str = Field(pattern=r'^(?:[A-Z][A-Z0-9_]{1,39}|REVIEW_[a-f0-9]{16})$')
    description: str = Field(min_length=5, max_length=300)
    action: str = Field(min_length=1, max_length=50)
    role_ids: list[int] = Field(max_length=5)
    relations: list[Literal['creator', 'budget_owner', 'elected_owner']] = Field(max_length=3)

    @model_validator(mode='after')
    def responsibility(self):
        if not (self.role_ids or self.relations):
            raise ValueError('Jeder Schritt benötigt mindestens eine Zuständigkeit.')
        if len(set(self.role_ids)) != len(self.role_ids) or len(set(self.relations)) != len(self.relations):
            raise ValueError('Zuständigkeiten dürfen nicht doppelt vorkommen.')
        if not self.description.strip() or not self.action.strip():
            raise ValueError('Bitte verständliche Beschreibungen und Aktionen angeben.')
        if any(ord(c) < 32 for c in self.description + self.action):
            raise ValueError('Steuerzeichen sind nicht erlaubt.')
        return self


class Branch(Strict):
    key: str
    name: str = Field(min_length=3, max_length=100)
    steps: list[Step] = Field(min_length=2, max_length=20)

    @model_validator(mode='after')
    def ordering(self):
        if self.key not in BRANCHES:
            raise ValueError('Unbekannter Prozesspfad.')
        ids = [s.id for s in self.steps]
        if any(i.startswith('REVIEW_') and not re.fullmatch(r'REVIEW_[a-f0-9]{16}', i) for i in ids):
            raise ValueError('Ungültige Kennung einer zusätzlichen Prüfung.')
        if len(set(ids)) != len(ids):
            raise ValueError('Ein Schritt darf pro Prozesspfad nur einmal vorkommen.')
        core = [i for i in ids if not i.startswith('REVIEW_')]
        if core != REQUIRED[self.key]:
            raise ValueError('Die erforderlichen Finanzschritte müssen vollständig in ihrer Reihenfolge bleiben.')
        if ids[-1] != REQUIRED[self.key][-1]:
            raise ValueError('Nach dem Abschluss darf kein weiterer Schritt folgen.')
        mandatory = {s['id']: s for b in standard_document()['branches'] if b['key']==self.key for s in b['steps']}
        for step in self.steps:
            if step.id in mandatory:
                required = mandatory[step.id]
                if step.role_ids != required['role_ids'] or step.relations != required['relations']:
                    raise ValueError('Zuständigkeiten der verbindlichen Finanzschritte bleiben erhalten. Zusätzliche Prüfungen können frei zugeordnet werden.')
        return self


class Document(Strict):
    policy_version: Literal[3] = 3
    title: str = Field(min_length=3, max_length=100)
    note: str = Field(max_length=2000)
    branches: list[Branch] = Field(min_length=9, max_length=9)
    incoming_required_fields: list[IncomingField] = Field(default_factory=list, max_length=6)
    thresholds: Thresholds = Field(default_factory=lambda: Thresholds(**DEFAULT_THRESHOLDS))
    bank_statement_closure: bool = False
    bank_require_allocation: bool = False
    # Separate from thresholds: treasury cannot raise its own waiver authority.
    waiver_limit_eur: str = Field(default=DEFAULT_WAIVER_LIMIT, pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?$', max_length=15)

    @model_validator(mode='after')
    def paths(self):
        if len(self.incoming_required_fields) != len(set(self.incoming_required_fields)):
            raise ValueError('Pflichtfelder dürfen nicht doppelt vorkommen.')
        if {b.key for b in self.branches} != BRANCHES:
            raise ValueError('Alle neun Prozesspfade müssen genau einmal vorhanden sein.')
        return self


def validated(value, role_ids):
    if value.get('policy_version', 1) == 1:
        from processes.contract_v1 import validated as legacy_validated
        return legacy_validated(value, role_ids)
    if value.get('policy_version') == 2:
        from processes.contract_v2 import validated as v2_validated
        return v2_validated(value, role_ids)
    doc = Document.model_validate(value)
    for branch in doc.branches:
        for step in branch.steps:
            if not set(step.role_ids) <= set(role_ids):
                raise ValueError('Eine ausgewählte App-Rolle existiert nicht.')
    result = doc.model_dump()
    # Historical signatures bind the exact old document shape. Never add a
    # default field while verifying an already-signed legacy document.
    if 'incoming_required_fields' not in doc.model_fields_set:
        result.pop('incoming_required_fields')
    if 'thresholds' not in doc.model_fields_set:
        result.pop('thresholds')
    if 'bank_statement_closure' not in doc.model_fields_set:
        result.pop('bank_statement_closure')
    if 'bank_require_allocation' not in doc.model_fields_set:
        result.pop('bank_require_allocation')
    if 'waiver_limit_eur' not in doc.model_fields_set:
        result.pop('waiver_limit_eur')
    return result


def document_policy(document):
    if document.get('policy_version', 1) == 1:
        from processes.contract_v1 import POLICY as legacy_policy
        return legacy_policy
    if document.get('policy_version') == 2:
        from processes.contract_v2 import POLICY as v2_policy
        return v2_policy
    policy = {**POLICY, **document_thresholds(document)}
    if 'bank_statement_closure' in document:
        policy['bank_statement_closure'] = document['bank_statement_closure']
    if 'bank_require_allocation' in document:
        policy['bank_require_allocation'] = document['bank_require_allocation']
    if 'waiver_limit_eur' in document:
        policy['waiver_limit_eur'] = document['waiver_limit_eur']
    return policy
