from fastapi import APIRouter

from app.api.v1 import (
    audit,
    auth,
    dashboard,
    expiry,
    explanations,
    forecasts,
    health,
    inventory,
    network,
    procurement,
    redistribution,
    registrations,
    reports,
    settings,
    simulations,
    simulator,
    users,
)

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(health.router)
v1_router.include_router(auth.router)
v1_router.include_router(users.router)
v1_router.include_router(users.permissions_router)
v1_router.include_router(registrations.router)
v1_router.include_router(dashboard.router)
v1_router.include_router(inventory.router)
v1_router.include_router(forecasts.router)
v1_router.include_router(expiry.router)
v1_router.include_router(redistribution.proposals_router)
v1_router.include_router(redistribution.router)
v1_router.include_router(procurement.suggestions_router)
v1_router.include_router(procurement.router)
v1_router.include_router(explanations.router)
v1_router.include_router(simulations.router)
v1_router.include_router(network.router)
v1_router.include_router(reports.router)
v1_router.include_router(settings.router)
v1_router.include_router(audit.router)
v1_router.include_router(simulator.router)
