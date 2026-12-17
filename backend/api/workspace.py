"""The home page only receives data the current user can read."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from core.access import access_summary
from core.security import valid_access_token
from database import get_db
from models.organizational_unit import OrganizationalUnit
from models.mailbox import MailboxConfiguration


router = APIRouter(prefix="/workspace", tags=["workspace"])


def background_poll(request: Request):
    # Automatic menu and dashboard refreshes are not user activity, even in a visible tab.
    request.state.background_poll = True


@router.get("/counts", dependencies=[Depends(background_poll)])
def navigation_counts(db: Session = Depends(get_db), token: dict = Depends(valid_access_token)):
    from api.inbox import open_mail_count
    from core.workspace import build_workspace

    access = access_summary(db, token)
    if "invoice.read" not in access["permissions"]:
        raise HTTPException(403, "Keine Berechtigung für diese Funktion.")
    tasks = build_workspace(db, token, access, tasks_only=True)["tasks"]["counts"]["all"]
    return {"tasks": tasks, "inbox": open_mail_count(db, token)}


@router.get("/refresh", dependencies=[Depends(background_poll)])
@router.get("")
def overview(db: Session = Depends(get_db), token: dict = Depends(valid_access_token),
             task_page: int = Query(1, ge=1), task_filter: Literal['all', 'review', 'approval', 'send', 'payment'] = 'all',
             info_page: int = Query(1, ge=1), info_filter: Literal['all', 'waiting', 'paid'] = 'all',
             debit_page: int = Query(1, ge=1),
             unit_id: int | None = Query(None, ge=0), unit_page: int = Query(1, ge=1)):
    access = access_summary(db, token)
    result = {"access": access}
    if "system.manage" in access["permissions"]:
        mailbox = db.get(MailboxConfiguration, 1)
        result["mailbox_configured"] = bool(mailbox and mailbox.active)
        from models.process import ProcessHead, ProcessVersion
        from processes.store import require_verified
        current = db.get(ProcessHead, 1)
        result['process_ready'] = False
        if current and current.active_id:
            try:
                require_verified(db, db.get(ProcessVersion, current.active_id))
                result['process_ready'] = True
            except HTTPException:
                pass
    if "organization.read" in access["permissions"]:
        result["organization_count"] = db.query(OrganizationalUnit).filter(
            OrganizationalUnit.id.in_(access["organization_ids"]),
            OrganizationalUnit.is_archived.is_(False),
        ).count()
    if "invoice.read" not in access["permissions"]:
        return result
    from core.budget_monitoring import statuses
    from core import budget_year
    from models.budget import Budget
    budgets = db.query(Budget).filter(Budget.org_unit_id.in_(access['finance_org_ids']),
                                     budget_year.available()).order_by(Budget.name).all()
    views = statuses(db, budgets)
    notices = [b for b in budgets if views[b.id]['state'] in {'yellow', 'orange', 'red'}]
    from core.budget_journal import budget_payment_totals
    payments = budget_payment_totals(db, [b.id for b in notices])
    result['budget_notices'] = [dict(id=b.id, name=b.name, monitoring=views[b.id],
        org_unit_name=b.org_unit.name, total_amount=b.total_amount, remaining_amount=b.remaining_amount,
        used_amount=b.total_amount - b.remaining_amount, outgoing_target=b.outgoing_target,
        **{key: payments.get(b.id, {}).get(key, 0) for key in
           ('paid_income_total', 'open_income_total', 'unconverted_invoice_count')}) for b in notices]
    from core.workspace import build_workspace
    result.update(build_workspace(db, token, access, task_page=task_page, task_filter=task_filter,
                                  info_page=info_page, info_filter=info_filter, debit_page=debit_page,
                                  unit_id=unit_id, unit_page=unit_page))
    return result
