from fastapi import APIRouter, Depends

from app.api.deps import enforce_rate_limit
from app.api.v1 import (
    accounts,
    ai,
    ai_cloud,
    auth,
    backups,
    budgets,
    categories,
    dashboard,
    goals,
    health,
    insights,
    merchants,
    net_worth,
    recurring,
    splits,
    statements,
    tax,
    transactions,
    wealth,
)

api_router = APIRouter(prefix="/api/v1", dependencies=[Depends(enforce_rate_limit)])
for module in (
    health,
    auth,
    accounts,
    categories,
    transactions,
    splits,
    statements,
    dashboard,
    budgets,
    merchants,
    net_worth,
    recurring,
    goals,
    tax,
    insights,
    ai,
    ai_cloud,
    backups,
    wealth,
):
    api_router.include_router(module.router)
