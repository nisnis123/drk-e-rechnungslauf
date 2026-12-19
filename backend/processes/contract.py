"""A bounded process language, with mandatory financial controls outside editing."""
from decimal import Decimal
from typing import Annotated, Literal
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator
from processes.standard import standard_document
from processes.fields import IncomingField
from processes.thresholds import ThresholdValues, Thresholds, amounts, DEFAULT_THRESHOLDS, DEFAULT_WAIVER_LIMIT, document_thresholds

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
        review = getattr(self, 'review', None)
        if not (self.role_ids or self.relations or (review and (review.approvers or review.board))):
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


Amount = Annotated[str, Field(pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?$')]
Reference = Annotated[int, Field(gt=0, le=2147483647)]


class Review(Strict):
    minimum: Amount | None = None
    maximum: Amount | None = None
    currency: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    budgets: list[Reference] = Field(default_factory=list, max_length=50)
    units: list[Reference] = Field(default_factory=list, max_length=50)
    approvers: list[Reference] = Field(default_factory=list, max_length=20)
    board: bool = False
    inform: bool = False
    per_budget: bool = False
    mode: Literal['any', 'all', 'two'] = 'any'
    exclude_creator: bool = False
    exclude_previous: bool = False
    comment_required: bool = False
    checklist: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list, max_length=8)
    reminder_days: int | None = Field(default=None, ge=1, le=90)
    escalation_days: int | None = Field(default=None, ge=1, le=90)
    clarification: bool = False

    @model_validator(mode='after')
    def conditions(self):
        if self.minimum and self.maximum and Decimal(self.minimum) > Decimal(self.maximum):
            raise ValueError('Der Mindestbetrag darf den Höchstbetrag nicht überschreiten.')
        if self.units and self.budgets:
            raise ValueError('Bitte Organisationseinheiten oder Budgets auswählen.')
        if any(len(set(xs)) != len(xs) for xs in (self.units, self.budgets, self.approvers, self.checklist)):
            raise ValueError('Doppelte Einträge in der Prüfung sind nicht erlaubt.')
        if any(not t.strip() or any(ord(c) < 32 for c in t) for t in self.checklist):
            raise ValueError('Bitte jeden Prüfpunkt in einer Zeile benennen.')
        return self


class ReviewStep(Step):
    review: Review | None = None

    @model_validator(mode='after')
    def valid_review(self):
        r = self.review
        if not r:
            return self
        if not self.id.startswith('REVIEW_'):
            raise ValueError('Bedingungen sind nur an Zusatzprüfungen möglich.')
        if r.inform and (self.relations or self.role_ids or r.mode != 'any' or r.per_budget or
                         r.exclude_previous or r.exclude_creator or r.comment_required or r.checklist or
                         r.reminder_days or r.escalation_days or r.clarification):
            raise ValueError('Für E-Mail-Hinweise nur Empfängereinheiten und Bedingungen wählen.')
        if 'creator' in self.relations and (r.exclude_creator or r.mode == 'two' and not self.role_ids and len(self.relations) == 1 and not (r.approvers or r.board)):
            raise ValueError('Die gewählte Unabhängigkeit widerspricht der Zuständigkeit des Erstellers.')
        if r.per_budget and (r.approvers or r.board or self.role_ids or self.relations != ['budget_owner']):
            raise ValueError('Prüfungen je Budget brauchen die Budgetverantwortung als einzige Zuständigkeit.')
        if r.mode == 'all' and len(self.role_ids) + len(self.relations) + len(r.approvers) + int(r.board) < 2:
            raise ValueError('Für „alle Stellen“ mindestens zwei Zuständigkeiten auswählen.')
        return self


class ReviewBranch(Branch):
    steps: list[ReviewStep] = Field(min_length=2, max_length=20)


class ConditionalFields(Strict):
    payment_method: Literal['transfer', 'direct_debit', 'any']
    kind: Literal['any', 'invoice', 'credit', 'self_billed']
    fields: list[IncomingField] = Field(min_length=1, max_length=6)


class AmountRule(Strict):
    id: str = Field(pattern=r'^REVIEW_[a-f0-9]{16}$')
    outgoing: bool
    amount: Amount
    inclusive: bool
    inform: bool
    unit: Reference


class FlexibleDocument(Document):
    amount_rules: list[AmountRule] = Field(default_factory=list, max_length=30)
    disabled_limits: list[Literal['incoming_info', 'incoming_approval', 'outgoing_info', 'outgoing_approval']] = Field(default_factory=list, max_length=4)
    policy_version: Literal[4]
    branches: list[ReviewBranch] = Field(min_length=9, max_length=9)
    thresholds: ThresholdValues = Field(default_factory=lambda: ThresholdValues(**DEFAULT_THRESHOLDS))
    outgoing_thresholds: ThresholdValues | None = None
    treasury_limit: bool = False
    elected_limit: bool = False
    manual_separation: bool | None = None
    conditional_fields: list[ConditionalFields] = Field(default_factory=list, max_length=12)
    first_reminder_days: int | None = Field(default=None, ge=-90, le=90)
    second_reminder_days: int | None = Field(default=None, ge=0, le=90)

    @model_validator(mode='after')
    def reachable(self):
        ids = {s.id for b in self.branches for s in b.steps}
        seen = set()
        for rule in self.amount_rules:
            key = (rule.outgoing, Decimal(rule.amount), rule.inclusive, rule.inform, rule.unit)
            if rule.id in ids or key in seen:
                raise ValueError('Doppelte Wertgrenze für dieselbe Stelle.')
            ids.add(rule.id)
            seen.add(key)
        for rule in self.conditional_fields:
            if len(set(rule.fields)) != len(rule.fields):
                raise ValueError('Ein Pflichtfeld darf je Bedingung nur einmal gewählt werden.')
            if rule.kind == 'credit' and rule.payment_method == 'direct_debit':
                raise ValueError('Für Lieferantengutschriften ist keine Lastschrift möglich.')
        data = self.model_dump(exclude_unset=True)
        directions = {out: amounts(data, outgoing=out) for out in (False, True)}
        for lower, upper in directions.values():
            if lower.is_finite() and upper.is_finite() and lower >= upper:
                raise ValueError('Die Informationsgrenze muss kleiner als die Freigabegrenze sein.')
        for b in self.branches:
            foreign = b.key.endswith('_FOREIGN')
            lower, upper = directions[b.key.startswith('OUTGOING_')]
            # Retain inactive paths for later reactivation without discarding custom steps.
            if (b.key == 'INCOMING_MEDIUM' and lower.is_infinite()) or (b.key.endswith('_HIGH') and upper.is_infinite()):
                continue
            for step in b.steps:
                r = step.review
                if not r:
                    continue
                if r.currency and ((r.currency == 'EUR') == foreign):
                    raise ValueError('Die gewählte Währung passt nicht zum Rechnungsfall.')
                if foreign and (r.minimum or r.maximum) and not r.currency:
                    raise ValueError('Für Betragsgrenzen in Fremdwährung bitte die Währung festlegen.')
                low = Decimal(r.minimum or 0)
                high = Decimal(r.maximum or 'Infinity')
                if ((b.key == 'INCOMING_LOW' and (low >= lower or low > upper))
                    or (b.key == 'INCOMING_MEDIUM' and (low > upper or high < lower))
                    or (b.key == 'OUTGOING_DIRECT' and low > upper)
                    or (b.key.endswith('_HIGH') and high <= upper)):
                    raise ValueError(f'„{step.description}“ ist mit diesen Wertgrenzen nicht mehr erreichbar.')
        return self


def validated(value, role_ids):
    if value.get('policy_version', 1) == 1:
        from processes.contract_v1 import validated as legacy_validated
        return legacy_validated(value, role_ids)
    if value.get('policy_version') == 2:
        from processes.contract_v2 import validated as v2_validated
        return v2_validated(value, role_ids)
    doc = (FlexibleDocument if value.get('policy_version') == 4 else Document).model_validate(value)
    for branch in doc.branches:
        for step in branch.steps:
            if not set(step.role_ids) <= set(role_ids):
                raise ValueError('Eine ausgewählte App-Rolle existiert nicht.')
    if doc.policy_version == 4:
        return doc.model_dump(exclude_unset=True)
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
    if document.get('policy_version') == 4:
        policy['version'] = 4
        for flag, key in [('treasury_limit', 'outgoing_treasury_eur'), ('elected_limit', 'outgoing_elected_eur')]:
            if document.get(flag):
                policy[key] = 'lead_above_limit'
        for key in ('amount_rules', 'disabled_limits', 'outgoing_thresholds', 'manual_separation', 'conditional_fields',
                    'first_reminder_days', 'second_reminder_days'):
            if key in document:
                policy[key] = document[key]
    if 'bank_statement_closure' in document:
        policy['bank_statement_closure'] = document['bank_statement_closure']
    if 'bank_require_allocation' in document:
        policy['bank_require_allocation'] = document['bank_require_allocation']
    if 'waiver_limit_eur' in document:
        policy['waiver_limit_eur'] = document['waiver_limit_eur']
    return policy
