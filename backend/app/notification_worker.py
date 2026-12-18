"""Reconcile internal notifications every minute using configured delivery intervals."""
import argparse
import time

from core.operations import emit, operation
from database import SessionLocal
from models import registry  # noqa: F401
from workflows.notification_dispatch import run_notifications


@operation("notification-worker")
def tick():
    phase = 'RECONCILE'
    try:
        with SessionLocal() as db:
            from core.browser_sessions import get_configuration
            from workflows.treasury_review import reconcile
            from core.inbox_inline_migration import reconcile_inline_images
            images = reconcile_inline_images(db)
            configuration = get_configuration(db, locked=True)
            from core.budget_year import ensure_year, follow_rules, today
            if not ensure_year(db):
                follow_rules(db, today().year)
            from core.budget_monitoring import reconcile as reconcile_budgets
            reconcile_budgets(db)
            from workflows.top_level_approval import reconcile as reconcile_top_level
            top_level = reconcile_top_level(db)
            reviews = 0
            if configuration.active_provider:
                reviews = reconcile(db)
                from core.bank_review import reconcile as reconcile_bank_reviews
                reviews += reconcile_bank_reviews(db)
            db.commit()
            if images or reviews or top_level:
                emit("notification.reconcile", state="updated")
            phase = 'DISPATCH'
            count = run_notifications(db)
            db.commit()
            if count:
                emit("notification.dispatch", state="queued", count=count)
        return True
    except Exception as exc:
        emit("notification.run", step=phase, code="NOTIFICATION_FAILED", exc=exc)
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    while True:
        success = tick()
        if args.once:
            raise SystemExit(0 if success else 1)
        time.sleep(max(1, 60 - time.time() % 60))


if __name__ == '__main__':
    main()
