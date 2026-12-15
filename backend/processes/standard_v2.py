"""Version 2: budget approval and payment are the incoming four-eyes pair."""
from copy import deepcopy
from processes.fields import DEFAULT_REQUIRED


def step(id, description, action, roles=(), relations=()):
    return dict(id=id, description=description, action=action, role_ids=list(roles), relations=list(relations))


BUDGET = step('BUDGET_APPROVAL', 'Budgetverantwortung prüft und gibt die Rechnung frei', 'Zur Zahlung freigeben', relations=['budget_owner'])
LEAD = step('LEAD_APPROVAL', 'Übergeordnete Leitung prüft und genehmigt die Rechnung', 'Leitungsfreigabe bestätigen', relations=['elected_owner'])
PAID = step('MARK_AS_PAID', 'Kasse prüft und bestätigt die Zahlung oder lehnt sie ab', 'Zahlung bestätigen', [2])
SEND = step('SENT2CUSTOMER', 'Rechnung prüfen und an den Empfänger versenden', 'E-Mail prüfen und versenden', [2], ['budget_owner'])
FOLLOWUP = [step('REMINDER_1_SENT', 'Rechnung versandt; Zahlung noch offen', '1. Zahlungserinnerung senden', [2]),
            step('REMINDER_2_SENT', 'Erste Zahlungserinnerung versandt', '2. Zahlungserinnerung senden', [2]),
            step('DUNNING', 'Zweite Zahlungserinnerung versandt', 'Mahnverfahren dokumentieren', [2]),
            step('PROCESS_CLOSED', 'Zahlungseingang bestätigen und Vorgang abschließen', 'Zahlungseingang bestätigen', [2])]


def branch(key, name, steps):
    return dict(key=key, name=name, steps=steps)


_STANDARD = dict(policy_version=2, title='DRK-Standardprozess',
    note='Budgetfreigabe und Zahlung durch verschiedene Personen bei Eingängen. EUR-Ausgänge bis 1.000 EUR direkt; ab 500 EUR Leitungsinformation, darüber Leitungsfreigabe. Die Kasse versendet EUR-Ausgänge jeder Höhe direkt. Fremdwährungen immer mit zwei Personen.',
    branches=[
        branch('INCOMING_LOW', 'Eingang · unter 500 EUR', [BUDGET, PAID]),
        branch('INCOMING_MEDIUM', 'Eingang · 500 bis einschließlich 1.000 EUR', [BUDGET, PAID]),
        branch('INCOMING_HIGH', 'Eingang · über 1.000 EUR', [BUDGET, LEAD, PAID]),
        branch('INCOMING_FOREIGN', 'Eingang · Fremdwährung', [BUDGET, PAID]),
        branch('OUTGOING_DIRECT', 'Ausgang · bis einschließlich 1.000 EUR', [SEND, *FOLLOWUP]),
        branch('OUTGOING_HIGH', 'Ausgang · über 1.000 EUR', [LEAD, SEND, *FOLLOWUP]),
        branch('OUTGOING_TREASURY', 'Ausgang · durch Kasse erstellt (EUR)', [{**SEND, 'relations': []}, *FOLLOWUP]),
        branch('OUTGOING_FOREIGN', 'Ausgang · Fremdwährung', [
            step('FOREIGN_REVIEW', 'Erste Person prüft die Fremdwährungsrechnung', 'Prüfung bestätigen', [2], ['budget_owner']), SEND, *FOLLOWUP]),
    ])


def standard_document():
    return {**deepcopy(_STANDARD), 'incoming_required_fields': list(DEFAULT_REQUIRED)}
