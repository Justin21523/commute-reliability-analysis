from commute_reliability.api.routers.bus import router as bus_router
from commute_reliability.api.routers.cache import router as cache_router
from commute_reliability.api.routers.commute import router as commute_router
from commute_reliability.api.routers.eta import router as eta_router
from commute_reliability.api.routers.metro import router as metro_router
from commute_reliability.api.routers.ops import router as ops_router
from commute_reliability.api.routers.ranking import router as ranking_router
from commute_reliability.api.routers.settings import router as settings_router
from commute_reliability.api.routers.transfer import router as transfer_router

__all__ = [
    "bus_router",
    "cache_router",
    "commute_router",
    "eta_router",
    "metro_router",
    "ops_router",
    "ranking_router",
    "settings_router",
    "transfer_router",
]
