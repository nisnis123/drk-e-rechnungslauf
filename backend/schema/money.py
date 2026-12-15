"""Decimal arithmetic internally; retain JSON numbers for existing clients."""
from decimal import Decimal
from typing import Annotated

from pydantic import Field, PlainSerializer

SignedMoney = Annotated[
    Decimal, Field(max_digits=14, decimal_places=2, allow_inf_nan=False),
    PlainSerializer(float, return_type=float, when_used="json"),
]
Money = Annotated[SignedMoney, Field(ge=0)]
Percentage = Annotated[SignedMoney, Field(ge=0, le=100)]
