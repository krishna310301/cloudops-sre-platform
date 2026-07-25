from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
from math import isfinite
from time import perf_counter
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app import __version__
from app.config import get_settings
from app.database import SessionLocal, get_db, init_db
from app.logging import (
    REQUEST_ID_HEADER,
    configure_logging,
    reset_request_id,
    set_request_id,
)
from app.metrics import record_http_request, render_metrics
from app.models import Deployment, Incident, IncidentUpdate, Service
from app.prometheus import PrometheusClient, PrometheusError
from app.schemas import (
    DashboardSummaryRead,
    DeploymentCreate,
    DeploymentRead,
    IncidentCreate,
    IncidentDetail,
    IncidentRead,
    IncidentResolve,
    IncidentTimelineCreate,
    RequestSliRead,
    ServiceCreate,
    ServiceRead,
    ServiceStatusUpdate,
    ServiceUpdate,
)
from app.seed import seed_database

settings = get_settings()
configure_logging(settings.log_level, settings.log_format, settings.app_env)
logger = logging.getLogger("cloudops.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="CloudOps SRE Platform API",
    description="Reliability operations API for services, incidents, deployments, and SLO metrics.",
    version=__version__,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def request_id_from_header(header_value: str | None) -> str:
    if header_value:
        request_id = header_value.strip()
        if request_id and "\n" not in request_id and "\r" not in request_id:
            return request_id[:128]
    return uuid4().hex


def observe_http_request(request: Request, started_at: float, status_code: int) -> float:
    duration_seconds = perf_counter() - started_at
    route = getattr(request.scope.get("route"), "path", "unmatched")
    record_http_request(
        method=request.method,
        route=route,
        status_code=status_code,
        duration_seconds=duration_seconds,
    )
    return round(duration_seconds * 1000, 2)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    request_id = request_id_from_header(request.headers.get(REQUEST_ID_HEADER))
    token = set_request_id(request_id)
    started_at = perf_counter()

    try:
        response = await call_next(request)
    except Exception:
        duration_ms = observe_http_request(request, started_at, 500)
        logger.exception(
            "request failed",
            extra={
                "http": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": 500,
                    "duration_ms": duration_ms,
                    "client_ip": request.client.host if request.client else None,
                }
            },
        )
        raise
    else:
        duration_ms = observe_http_request(request, started_at, response.status_code)
        response.headers[REQUEST_ID_HEADER] = request_id
        logger.info(
            "request completed",
            extra={
                "http": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                    "client_ip": request.client.host if request.client else None,
                }
            },
        )
        return response
    finally:
        reset_request_id(token)


def calculate_mttr_minutes(incident: Incident) -> float | None:
    if not incident.resolved_at:
        return None
    started_at = incident.started_at
    resolved_at = incident.resolved_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if resolved_at.tzinfo is None:
        resolved_at = resolved_at.replace(tzinfo=timezone.utc)
    return round((resolved_at - started_at).total_seconds() / 60, 2)


def incident_to_read(incident: Incident) -> IncidentRead:
    return IncidentRead.model_validate(incident).model_copy(
        update={"mttr_minutes": calculate_mttr_minutes(incident)}
    )


def get_service_or_404(db: Session, service_id: int) -> Service:
    service = db.get(Service, service_id)
    if not service:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found")
    return service


def get_incident_or_404(db: Session, incident_id: int) -> Incident:
    incident = db.scalar(
        select(Incident)
        .options(selectinload(Incident.updates))
        .where(Incident.id == incident_id)
    )
    if not incident:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    return incident


def require_write_access() -> None:
    if settings.read_only_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Write operations are disabled in this environment",
        )


def get_prometheus_client() -> PrometheusClient | None:
    if not settings.prometheus_url.strip():
        return None
    return PrometheusClient(
        settings.prometheus_url,
        settings.prometheus_timeout_seconds,
    )


def validate_sli_value(rule_name: str, value: float | None) -> float | None:
    if value is None:
        return None
    if not isfinite(value):
        raise PrometheusError(f"{rule_name} returned a non-finite value")
    if rule_name == "cloudops:sli_eligible_requests:rate5m":
        if value < 0:
            raise PrometheusError(f"{rule_name} returned a negative request rate")
        return value
    if not 0 <= value <= 1:
        raise PrometheusError(f"{rule_name} returned a ratio outside [0, 1]")
    return value


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "environment": settings.app_env}


@app.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "alive", "environment": settings.app_env}


@app.get("/ready")
def readiness(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        logger.warning(
            "database readiness check failed",
            extra={"event": "database.readiness_failed"},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database readiness check failed",
        ) from error
    return {
        "status": "ready",
        "database": "reachable",
        "environment": settings.app_env,
    }


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> Response:
    payload, content_type = render_metrics()
    return Response(content=payload, media_type=content_type)


@app.get("/sli", response_model=RequestSliRead)
def request_slis(
    client: PrometheusClient | None = Depends(get_prometheus_client),
) -> RequestSliRead:
    namespace = settings.prometheus_namespace.strip() or settings.app_env
    response = {
        "source": "prometheus-recording-rules",
        "source_state": "unconfigured",
        "window": "5m",
        "namespace": namespace,
        "service": settings.prometheus_service,
        "eligible_requests_per_second": None,
        "availability_ratio": None,
        "latency_le_500ms_ratio": None,
    }
    if client is None:
        return RequestSliRead(**response)

    rule_fields = {
        "cloudops:sli_eligible_requests:rate5m": "eligible_requests_per_second",
        "cloudops:sli_availability:ratio_rate5m": "availability_ratio",
        "cloudops:sli_latency_le_500ms:ratio_rate5m": "latency_le_500ms_ratio",
    }
    try:
        for rule_name, field_name in rule_fields.items():
            response[field_name] = validate_sli_value(
                rule_name,
                client.query_scalar(
                    rule_name,
                    namespace,
                    settings.prometheus_service,
                ),
            )
    except PrometheusError:
        logger.warning(
            "Prometheus SLI query failed",
            exc_info=True,
            extra={"event": "prometheus.sli_query_failed"},
        )
        for field_name in rule_fields.values():
            response[field_name] = None
        response["source_state"] = "unavailable"
        return RequestSliRead(**response)

    response["source_state"] = (
        "available"
        if all(response[field] is not None for field in rule_fields.values())
        else "no_data"
    )
    return RequestSliRead(**response)


@app.get("/demo/cpu")
def cpu_load_demo(
    duration_ms: int = Query(default=250, ge=10, le=2000),
) -> dict[str, int | str]:
    """Bounded CPU work used only to demonstrate Kubernetes HPA scale-out."""
    if not settings.demo_mode:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    started = perf_counter()
    deadline = started + (duration_ms / 1000)
    checksum = 0
    iterations = 0

    while perf_counter() < deadline:
        iterations += 1
        checksum = (checksum + (iterations * iterations)) % 1_000_003

    elapsed_ms = int((perf_counter() - started) * 1000)
    return {
        "status": "ok",
        "purpose": "hpa-demo",
        "requested_ms": duration_ms,
        "elapsed_ms": elapsed_ms,
        "iterations": iterations,
        "checksum": checksum,
    }


@app.get("/services", response_model=list[ServiceRead])
def list_services(db: Session = Depends(get_db)) -> list[Service]:
    return list(db.scalars(select(Service).order_by(Service.name)))


@app.post(
    "/services",
    response_model=ServiceRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_write_access)],
)
def create_service(payload: ServiceCreate, db: Session = Depends(get_db)) -> Service:
    service = Service(**payload.model_dump(mode="json"))
    db.add(service)
    db.commit()
    db.refresh(service)
    logger.info(
        "service created",
        extra={
            "event": "service.created",
            "service_id": service.id,
            "service_name": service.name,
        },
    )
    return service


@app.patch(
    "/services/{service_id}",
    response_model=ServiceRead,
    dependencies=[Depends(require_write_access)],
)
def update_service(
    service_id: int, payload: ServiceUpdate, db: Session = Depends(get_db)
) -> Service:
    service = get_service_or_404(db, service_id)
    for field, value in payload.model_dump(exclude_unset=True, mode="json").items():
        setattr(service, field, value)
    db.commit()
    db.refresh(service)
    logger.info(
        "service updated",
        extra={
            "event": "service.updated",
            "service_id": service.id,
            "service_name": service.name,
        },
    )
    return service


@app.patch(
    "/services/{service_id}/status",
    response_model=ServiceRead,
    dependencies=[Depends(require_write_access)],
)
def update_service_status(
    service_id: int, payload: ServiceStatusUpdate, db: Session = Depends(get_db)
) -> Service:
    service = get_service_or_404(db, service_id)
    service.status = payload.status
    db.commit()
    db.refresh(service)
    logger.info(
        "service status updated",
        extra={
            "event": "service.status_updated",
            "service_id": service.id,
            "service_name": service.name,
            "service_status": service.status,
        },
    )
    return service


@app.get("/incidents", response_model=list[IncidentRead])
def list_incidents(db: Session = Depends(get_db)) -> list[IncidentRead]:
    incidents = db.scalars(select(Incident).order_by(Incident.created_at.desc())).all()
    return [incident_to_read(incident) for incident in incidents]


@app.post(
    "/incidents",
    response_model=IncidentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_write_access)],
)
def create_incident(payload: IncidentCreate, db: Session = Depends(get_db)) -> IncidentRead:
    get_service_or_404(db, payload.service_id)
    incident = Incident(**payload.model_dump())
    db.add(incident)
    db.flush()
    db.add(
        IncidentUpdate(
            incident_id=incident.id,
            message=f"Incident opened with severity {incident.severity}.",
            status=incident.status,
        )
    )
    db.commit()
    db.refresh(incident)
    logger.info(
        "incident created",
        extra={
            "event": "incident.created",
            "incident_id": incident.id,
            "service_id": incident.service_id,
            "incident_status": incident.status,
            "severity": incident.severity,
        },
    )
    return incident_to_read(incident)


@app.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident(incident_id: int, db: Session = Depends(get_db)) -> IncidentDetail:
    incident = get_incident_or_404(db, incident_id)
    return IncidentDetail.model_validate(incident).model_copy(
        update={"mttr_minutes": calculate_mttr_minutes(incident)}
    )


@app.post(
    "/incidents/{incident_id}/updates",
    response_model=IncidentDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_write_access)],
)
def add_incident_update(
    incident_id: int, payload: IncidentTimelineCreate, db: Session = Depends(get_db)
) -> IncidentDetail:
    incident = get_incident_or_404(db, incident_id)
    incident.status = payload.status
    db.add(
        IncidentUpdate(
            incident_id=incident.id,
            message=payload.message,
            status=payload.status,
        )
    )
    db.commit()
    logger.info(
        "incident timeline updated",
        extra={
            "event": "incident.timeline_updated",
            "incident_id": incident.id,
            "service_id": incident.service_id,
            "incident_status": incident.status,
        },
    )
    return get_incident(incident_id, db)


@app.patch(
    "/incidents/{incident_id}/resolve",
    response_model=IncidentDetail,
    dependencies=[Depends(require_write_access)],
)
def resolve_incident(
    incident_id: int, payload: IncidentResolve, db: Session = Depends(get_db)
) -> IncidentDetail:
    incident = get_incident_or_404(db, incident_id)
    incident.status = "resolved"
    incident.resolved_at = datetime.now(timezone.utc)
    db.add(
        IncidentUpdate(
            incident_id=incident.id,
            message=payload.message,
            status="resolved",
        )
    )
    db.commit()
    logger.info(
        "incident resolved",
        extra={
            "event": "incident.resolved",
            "incident_id": incident.id,
            "service_id": incident.service_id,
            "incident_status": incident.status,
        },
    )
    return get_incident(incident_id, db)


@app.get("/deployments", response_model=list[DeploymentRead])
def list_deployments(db: Session = Depends(get_db)) -> list[Deployment]:
    return list(db.scalars(select(Deployment).order_by(Deployment.deployed_at.desc())))


@app.post(
    "/deployments",
    response_model=DeploymentRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_write_access)],
)
def create_deployment(payload: DeploymentCreate, db: Session = Depends(get_db)) -> Deployment:
    get_service_or_404(db, payload.service_id)
    values = payload.model_dump(exclude_none=True)
    deployment = Deployment(**values)
    db.add(deployment)
    db.commit()
    db.refresh(deployment)
    logger.info(
        "deployment registered",
        extra={
            "event": "deployment.registered",
            "deployment_id": deployment.id,
            "service_id": deployment.service_id,
            "deployment_status": deployment.status,
            "version": deployment.version,
            "commit_sha": deployment.commit_sha,
        },
    )
    return deployment


@app.get("/summary", response_model=DashboardSummaryRead)
def get_summary(db: Session = Depends(get_db)) -> DashboardSummaryRead:
    services = db.scalars(select(Service)).all()
    incidents = db.scalars(select(Incident)).all()
    deployments = db.scalars(select(Deployment).order_by(Deployment.deployed_at.desc())).all()

    resolved_durations = [
        (incident.resolved_at - incident.started_at).total_seconds() / 60
        for incident in incidents
        if incident.resolved_at
    ]
    open_incidents = [incident for incident in incidents if incident.status != "resolved"]
    open_by_severity = {severity: 0 for severity in ["P1", "P2", "P3", "P4"]}
    for incident in open_incidents:
        open_by_severity[incident.severity] += 1

    degraded_down_services = [
        service for service in services if service.status in {"degraded", "down"}
    ]
    critical = any(incident.severity == "P1" for incident in open_incidents) or any(
        service.status == "down" for service in services
    )
    platform_status = "critical" if critical else "degraded" if open_incidents or degraded_down_services else "operational"

    failed_deployments = db.scalar(
        select(func.count()).select_from(Deployment).where(Deployment.status == "failed")
    )
    reliability = []
    for service in services:
        sli_uptime = 100.0 if service.status in {"healthy", "maintenance"} else 0.0
        error_budget = round(100 - service.slo_target, 2)
        burn = round(max(0.0, service.slo_target - sli_uptime), 2)
        remaining = round(max(0.0, error_budget - burn), 2)
        if remaining <= 0 and burn > 0:
            budget_status = "exhausted"
        elif error_budget > 0 and remaining <= error_budget * 0.25:
            budget_status = "at_risk"
        else:
            budget_status = "healthy"
        reliability.append(
            {
                "service_id": service.id,
                "name": service.name,
                "status": service.status,
                "slo_target": service.slo_target,
                "sli_uptime_percent": sli_uptime,
                "error_budget_percent": error_budget,
                "error_budget_remaining_percent": remaining,
                "error_budget_burn_percent": burn,
                "error_budget_status": budget_status,
            }
        )

    return DashboardSummaryRead(
        write_operations_enabled=not settings.read_only_mode,
        total_services=len(services),
        healthy_services=len([service for service in services if service.status == "healthy"]),
        degraded_down_services=len(degraded_down_services),
        open_incidents=len(open_incidents),
        average_mttr_minutes=round(sum(resolved_durations) / len(resolved_durations), 2)
        if resolved_durations
        else None,
        failed_deployments=failed_deployments or 0,
        last_deployment=deployments[0] if deployments else None,
        current_platform_status=platform_status,
        open_incidents_by_severity=open_by_severity,
        services_meeting_slo=len(
            [service for service in reliability if service["sli_uptime_percent"] >= service["slo_target"]]
        ),
        services_breaching_slo=len(
            [service for service in reliability if service["sli_uptime_percent"] < service["slo_target"]]
        ),
        average_sli_uptime_percent=round(
            sum(service["sli_uptime_percent"] for service in reliability) / len(reliability), 2
        )
        if reliability
        else None,
        service_reliability=reliability,
    )
