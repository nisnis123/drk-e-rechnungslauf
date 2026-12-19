"""Internal mail policy. The treasury digest follows German civil time on every host."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from core.browser_sessions import get_configuration
from models.notifications import NotificationPreference

INTERVALS = {'immediate': 'Sofort', '1h': 'Alle 1h', '8h': 'Alle 8h', '12h': 'Alle 12h',
             'daily': 'Einmal am Tag', 'weekly': 'Einmal in der Woche', 'never': 'Nie'}


@dataclass(frozen=True)
class MailType:
    label: str
    description: str
    interval: str
    personal: bool = True
    important: bool = False
    notify_actor: bool = False


KINDS = {
    'process_info': MailType('Rechnungsinformation', 'Die im Prozess gewählten Einheiten werden per E-Mail informiert.', 'immediate', False, True, notify_actor=True),
    'bank_warning': MailType('Zahlung ohne vollständige Freigabe', 'Hinweis an {board} in der nächsten Übersicht, spätestens zum täglichen Informationstermin.', 'daily', False, True, notify_actor=True),
    'budget_locked': MailType('Gesperrte Budgets', 'Verpflichtende Sperrmeldung an Budgetverantwortung und {board}, auch bei eigener Aktion.', 'immediate', False, True, notify_actor=True),
    'budget_warning': MailType('Budgetampel · Warnungen', 'Gelbe und orange Hinweise je Budget in der nächsten E-Mail an {board}, ansonsten zum Informationstermin.', 'daily', False, True),
    'direct_debit_info': MailType('Angekündigte Lastschriften', 'Automatische Einzüge erscheinen als Information in der Kassenübersicht um 17 Uhr.', 'daily', False, True, notify_actor=True),
    'incoming_cancellation': MailType('Lieferantenstornos und Rückzahlungen', 'Prozessabbruch, Rückzahlungsprüfung und Budgetgutschrift an Kasse und Budgetverantwortliche.', 'immediate', False, True, notify_actor=True),
    'task': MailType('Neue Aufgaben', 'Nächster zuständiger Bearbeiter; eigene Aktionen bleiben still.', 'immediate', False, True),
    'outgoing_send': MailType('Ausgangsrechnungen zum Versand', 'Frühestens 60 Minuten nach Zuweisung. Für die Kasse um 17 Uhr, für andere Zuständige zur vollen Stunde.', '1h', False, True),
    'tasks': MailType('Offene Aufgaben des Kassiers', 'Offene Aufgaben der Kasse erscheinen gesammelt um 17 Uhr deutscher Zeit.', 'daily', False, True),
    'completed': MailType('Abgeschlossene Ausgangsrechnungen', 'Nach Zahlungseingang an unmittelbare Budgetverantwortliche und Ersteller.', '12h'),
    'paid': MailType('Abgeschlossene Eingangsrechnungen', 'Zahlungsabschluss an bisherige Bearbeiter.', 'daily'),
    'declined': MailType('Abgelehnte Rechnungen', 'Ablehnung an bisherige Bearbeiter.', 'daily', True, True),
    'status': MailType('Fortschritt eines Vorgangs', 'Änderungen an bisherige Bearbeiter; entfällt bei Abschluss.', 'daily'),
    'approval': MailType('Erforderliche Leitungsfreigaben', 'Freigabeaufforderungen an eine andere Person in der übergeordneten Leitung.', 'immediate', False, True),
    'leadership_info': MailType('Leitungsinformationen', 'Informationen an übergeordnete Leitungen ohne weitere Freigabe.', 'daily', True, True),
    'budget_overrun': MailType('Budgetüberschreitungen', 'Informationen an {board} bei überschrittenem Budget.', 'daily', True, True),
    'budget_created': MailType('Neue Budgets', 'Informationen an die Budgetverantwortlichen.', 'daily'),
    'budget_updated': MailType('Geänderte Budgets', 'Informationen an die Budgetverantwortlichen.', 'daily'),
    'sent_copy': MailType('Interne Versandinformationen', 'Bestätigte Kundenversände erscheinen um 17 Uhr in der Kassenübersicht. Eigene Versände sind ausgenommen.', 'daily'),
    'reminder': MailType('Erinnerungen und Eskalationen', 'Erinnerungen ab vier Tagen. Übergeordnete Stellen erfahren ab sieben Tagen von überfälligen Vorgängen zur Kenntnis. Bei Ausgangsrechnungen gilt die Zahlungsfrist.', 'daily', False, True, notify_actor=True),
    'inbox_reminder': MailType('Unbearbeiteter Posteingang', 'Ab vier Tagen an das Sekretariat; ab sieben Tagen zusätzlich an {board}. Bei täglichem oder wöchentlichem Versand: Sekretariat um 10 Uhr, {board} um 16 Uhr Serverzeit.', 'daily', False, True, notify_actor=True),
}


BERLIN = ZoneInfo('Europe/Berlin')
TREASURY_ONLY = {'tasks', 'direct_debit_info', 'sent_copy'}
TREASURY_KINDS = TREASURY_ONLY | {'outgoing_send', 'reminder'}
# Internal schedule only. The public interval catalog remains role-independent.
TREASURY_DAILY = 'treasury_daily'
FIXED_INTERVALS = {'process_info': 'immediate', 'bank_warning': 'daily', 'budget_locked': 'immediate', 'outgoing_send': '1h'}


def allowed_interval(kind, interval):
    return interval in ({'daily', 'never'} if kind in TREASURY_ONLY else INTERVALS)


def policies(db):
    saved = (get_configuration(db).organization or {}).get('notification_policies', {})
    result = {}
    for kind, spec in KINDS.items():
        rule = saved.get(kind, {})
        interval = FIXED_INTERVALS.get(kind, rule.get('interval', spec.interval))
        # Migrate older 12h/immediate settings on read, preserving explicit opt-outs.
        if kind in TREASURY_ONLY and interval != 'never':
            interval = 'daily'
        result[kind] = {'interval': interval, 'user_overridable': bool(spec.personal and rule.get('user_overridable', False))}
    return result


def effective_interval(db, kind, user_id=None):
    if kind in FIXED_INTERVALS:
        return FIXED_INTERVALS[kind]
    spec, policy = KINDS[kind], policies(db)[kind]
    if policy['interval'] == 'never' or not policy['user_overridable'] or user_id is None:
        return policy['interval']
    preference = db.get(NotificationPreference, user_id)
    value = (preference.intervals or {}).get(kind) if preference else None
    if allowed_interval(kind, value) and not (value == 'never' and spec.important):
        return value
    return policy['interval']


def treasury_schedule(kind, roles):
    return kind in TREASURY_KINDS and 'treasurer' in roles


def delivery_interval(db, kind, person):
    """Use the same recipient-specific schedule when planning and releasing mail."""
    if kind in TREASURY_ONLY and 'treasurer' not in person.roles:
        return 'never'
    interval = effective_interval(db, kind, person.user_id)
    if interval != 'never' and treasury_schedule(kind, person.roles):
        return TREASURY_DAILY
    return interval


def delivery_hour(kind, roles=()):
    # Dual-role recipients get one intake digest during their office hours.
    return 10 if kind == 'inbox_reminder' and 'secretary' in roles else 16


def hourly_cutoff(now):
    return now.replace(minute=0, second=0, microsecond=0)


def in_delivery_slot(interval, now, *, hour=16):
    if interval == 'immediate':
        return True
    if interval == 'never' or now.minute != 0:
        return False
    if interval == TREASURY_DAILY:
        return now.replace(tzinfo=timezone.utc).astimezone(BERLIN).hour == 17
    if interval not in {'daily', 'weekly'}:
        return True
    local = now.replace(tzinfo=timezone.utc).astimezone()
    return local.hour == hour and (interval != 'weekly' or local.weekday() == 5)


def calendar_slot(now, interval, *, hour=16):
    local = now.replace(tzinfo=timezone.utc).astimezone()
    day = local.date()
    if interval == 'weekly':
        day -= timedelta(days=(day.weekday() - 5) % 7)
    # A naive local datetime resolves DST for the slot's date, not today's offset.
    slot = datetime.combine(day, datetime.min.time()).replace(hour=hour)
    if slot > local.replace(tzinfo=None):
        slot -= timedelta(days=7 if interval == 'weekly' else 1)
    return slot.astimezone(timezone.utc).replace(tzinfo=None)


def is_due(interval, now, first_at, latest=None, *, hour=16):
    if not in_delivery_slot(interval, now, hour=hour):
        return False
    if interval == 'immediate':
        return True
    if interval in {'daily', 'weekly'}:
        local = now.replace(tzinfo=timezone.utc).astimezone()
        # Also prevents a second weekly mail when a role change moves today's slot.
        if latest and latest.replace(tzinfo=timezone.utc).astimezone().date() >= local.date():
            return False
        slot = calendar_slot(now, interval, hour=hour)
        return first_at <= slot and (latest is None or latest < slot)
    slot = hourly_cutoff(now)
    if first_at > slot or (latest and latest >= slot):
        return False
    return interval in {'1h', TREASURY_DAILY} or slot >= (latest or first_at) + timedelta(hours=int(interval[:-1]))
