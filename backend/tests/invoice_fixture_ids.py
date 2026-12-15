"""Stable, valid UUIDs for fixtures addressed by several test cases."""
from uuid import UUID


def invoice_fixture_id(number):
    return str(UUID(int=number, version=4))
