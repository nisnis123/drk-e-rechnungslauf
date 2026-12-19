"""Display the active root unit's name without changing historical records."""
from models.organizational_unit import OrganizationalUnit


def root(db):
    roots = db.query(OrganizationalUnit).filter_by(parent_id=None, is_archived=False).limit(2).all()
    return roots[0] if len(roots) == 1 else None


def board_name(db, budget=None):
    from core.budget_monitoring import board_unit
    unit = board_unit(budget) if budget else root(db)
    return unit.name if unit else 'Oberstes Gremium'
