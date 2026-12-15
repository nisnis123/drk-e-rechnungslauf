"""Search within a budget query that the caller has already scoped."""
import re

from sqlalchemy import or_

from models.budget import Budget
from models.organizational_unit import OrganizationalUnit


def search_budgets(query, search, *, description=False, organization=True):
    for term in (search or "").split(maxsplit=7):
        identifier = re.fullmatch(r"([bB#]?)([0-9]{1,10})", term)
        if identifier and identifier[1]:
            query = query.filter(Budget.id == int(identifier[2]))
            continue
        criteria = [Budget.name.icontains(term, autoescape=True)]
        if identifier:
            criteria.append(Budget.id == int(identifier[2]))
        if description:
            criteria.append(Budget.description.icontains(term, autoescape=True))
        if organization:
            criteria.append(Budget.org_unit.has(OrganizationalUnit.name.icontains(term, autoescape=True)))
        query = query.filter(or_(*criteria))
    return query
