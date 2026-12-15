"""
API-Paket für das Rechnungsverwaltungssystem.
Stellt die Router für die verschiedenen Endpunkte bereit.
"""
from api.users import router as users_router
from api.invoices import router as invoices_router
from api.budgets import router as budgets_router
from api.org_units import router as org_units_router
from api.dashboard import router as dashboard_router
from api.workflows import router as workflows_router

__all__ = ["users_router", "invoices_router", "budgets_router", "org_units_router",
           "dashboard_router", "workflows_router"]
