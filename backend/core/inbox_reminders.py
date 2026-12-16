"""Current, unprocessed inbox cases and their board escalation scope."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import defer

from core.browser_sessions import utcnow
from core.org_memberships import responsible_in, responsible_users
from models.budget import Budget
from models.mailbox import InboxDocument, InboxMessage
from models.organizational_unit import OrganizationalUnit


@dataclass
class InboxTask:
    document: InboxDocument
    last_activity: datetime
    revisions: tuple
    board_users: set
    budget_name: str | None

    def detail(self, now):
        days = max(0, (now - self.last_activity).days)
        age = f' · {days} T. offen' if days else ''
        return f'Rechnungseingang prüfen und erfassen{age}\n{self.budget_name or "Budget noch offen"}'



def open_inbox_tasks(db):
    # Original bytes and complete mail bodies are never needed for reminders.
    rows = db.query(InboxDocument).options(defer(InboxDocument.content), defer(InboxDocument.extracted)).join(InboxMessage).filter(
        InboxMessage.status.notin_(['processed', 'irrelevant', 'spam', 'fraud'])).order_by(
        InboxDocument.created_at, InboxDocument.id).all()
    bundles = defaultdict(list)
    for row in rows:
        bundles[(row.message_id, row.related_to or row.id)].append(row)
    roots = {unit.id: {u.id for u in responsible_users(db, unit.id)}
             for unit in db.query(OrganizationalUnit).filter_by(parent_id=None, is_archived=False)}
    all_board_users = set().union(*roots.values()) if roots else set()
    result = []
    for row in rows:
        if row.related_to or row.status not in {'new', 'assigned', 'quarantined'} or row.invoice_id:
            continue
        group = bundles[(row.message_id, row.id)]
        if any(item.invoice_id or item.status == 'converted' for item in group):
            continue
        budget = db.get(Budget, row.budget_id) if row.budget_id else None
        board = all_board_users
        if budget:
            unit, visited = budget.org_unit, set()
            while unit and unit.parent_id and unit.id not in visited:
                visited.add(unit.id)
                unit = unit.parent
            board = roots.get(unit.id, set()) if unit and not unit.parent_id else set()
        result.append(InboxTask(row, max(value for item in group for value in
            (item.created_at, item.modified_at) if value),
            tuple(sorted((item.id, item.version, item.status, item.budget_id) for item in group)),
            board, budget.name if budget else None))
    return result


def board_portfolios(tasks, now):
    portfolios = defaultdict(list)
    for task in tasks:
        for user_id in task.board_users:
            portfolios[user_id].append(task)
    return {user_id: rows for user_id, rows in portfolios.items()
            if any(now - task.last_activity >= timedelta(days=7) for task in rows)}


def escalated_document_ids(db, user_id, *, now=None):
    """Read-only overview, available only while this board has a due escalation."""
    # Avoid loading the entire reminder queue for non-board users on every menu refresh.
    roots = db.query(OrganizationalUnit.id).filter_by(parent_id=None, is_archived=False)
    if user_id is None or not responsible_in(db, user_id, roots):
        return set()
    return {task.document.id for task in board_portfolios(open_inbox_tasks(db), now or utcnow()).get(user_id, [])}
