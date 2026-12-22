"""Internal allocations, separate from the supplier's immutable document."""
from decimal import Decimal
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator
from schema.money import SignedMoney

Quantity = Annotated[Decimal, Field(max_digits=18, decimal_places=6, allow_inf_nan=False)]


class BudgetShare(BaseModel):
    model_config = ConfigDict(extra='forbid')
    budget_id: int = Field(gt=0)
    amount: SignedMoney
    quantity: Quantity | None = None


class DistributionLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    position: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    amount: SignedMoney
    quantity: Quantity | None = None
    shares: list[BudgetShare] = Field(min_length=1, max_length=30)

    @model_validator(mode='after')
    def complete(self):
        if not self.amount or any(s.amount and (s.amount < 0) != (self.amount < 0) for s in self.shares):
            raise ValueError('Die Position darf nicht null sein und ihre Anteile müssen dasselbe Vorzeichen haben.')
        if sum(s.amount for s in self.shares) != self.amount:
            raise ValueError('Die Budgetanteile müssen genau den Positionsbetrag ergeben.')
        if len({s.budget_id for s in self.shares}) != len(self.shares):
            raise ValueError('Ein Budget darf pro Position nur einmal vorkommen.')
        if self.quantity is not None:
            if not self.quantity or any(not s.quantity or (s.quantity < 0) != (self.quantity < 0) for s in self.shares):
                raise ValueError('Teilmengen müssen das Vorzeichen der Positionsmenge haben und dürfen nicht null sein.')
            if sum(s.quantity for s in self.shares) != self.quantity:
                raise ValueError('Die Teilmengen müssen genau die gesamte Positionsmenge ergeben.')
            from core.invoice_document import rounded
            allocated = Decimal(0)
            for index, share in enumerate(self.shares):
                # Match the editor's half-up rounding, bounded by the cents still
                # available. Previously valid splits keep their exact amounts.
                remaining = self.amount - allocated
                expected = rounded(self.amount * share.quantity / self.quantity)
                if index == len(self.shares) - 1 or abs(expected) > abs(remaining):
                    expected = remaining
                if share.amount != expected:
                    raise ValueError('Beträge und Mengenanteile passen nicht zusammen.')
                allocated += share.amount
        elif any(s.quantity is not None for s in self.shares):
            raise ValueError('Für Teilmengen fehlt die gesamte Positionsmenge.')
        return self
