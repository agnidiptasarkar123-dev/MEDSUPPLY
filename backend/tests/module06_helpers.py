import datetime
import secrets
import tempfile
from pathlib import Path

from app.core.config import SecuritySettings
from app.core.security.permissions import UserRole
from app.db.migrations.runner import run_migrations
from app.db.session import create_db_engine, create_session_factory
from app.engine.procurement.domain import SupplierOption
from app.main import create_app
from app.models.workflow import SimulatedOperationalState, WorkflowRecord
from app.services.user_service import bootstrap_initial_admin, create_user
from app.services.workflow_service import (
    register_procurement_suggestion_workflow,
    register_transfer_proposal_workflow,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.engine.decision_intelligence.helpers import (
    AS_OF,
    make_procurement_suggestion,
    make_transfer_proposal,
)

JWT_TEST_SECRET = "M9kP2xR7tW4vZ8qN5bC3jL6hF1sD9gK4wE7yT2uI"
CSRF_TEST_SECRET = "Q3wE6rT9yU2iO5pA8sD1fG4hJ7kL0zX3cV6bN9mP"
STRONG_PASS = "CorrectHorseBatteryStaple2026!"


def make_test_settings(
    db_url: str = "sqlite:///:memory:",
    *,
    environment: str = "test",
    cookie_secure: bool = False,
    hsts_enabled: bool = False,
    fast_hash: bool = True,
) -> SecuritySettings:
    env_lit = (
        "production"
        if environment == "production"
        else ("development" if environment == "development" else "test")
    )
    return SecuritySettings(
        environment=env_lit,
        database_url=db_url,
        jwt_secret_key=JWT_TEST_SECRET,
        csrf_secret_key=CSRF_TEST_SECRET,
        cookie_secure=cookie_secure,
        hsts_enabled=hsts_enabled,
        trusted_origins=("http://testserver", "https://medsupply.local"),
        argon2_time_cost=1 if fast_hash else 3,
        argon2_memory_cost_kib=1024 if fast_hash else 65536,
        argon2_parallelism=1 if fast_hash else 2,
        login_rate_limit=50,
        write_rate_limit=100,
    )


def make_temp_sqlite_db() -> tuple[str, Engine, sessionmaker[Session]]:
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        path = tmp.name
    url = f"sqlite:///{path}"
    eng = create_db_engine(url)
    run_migrations(eng)
    return path, eng, create_session_factory(eng)


def build_test_app_with_users(
    db_path: Path | None = None,
    *,
    login_limit: int = 50,
    write_limit: int = 100,
) -> tuple[FastAPI, TestClient, Engine, sessionmaker[Session], dict[str, str]]:
    if db_path is None:
        _, eng, factory = make_temp_sqlite_db()
        url = str(eng.url)
    else:
        url = f"sqlite:///{db_path}"
        eng = create_db_engine(url)
        run_migrations(eng)
        factory = create_session_factory(eng)

    settings = make_test_settings(url).model_copy(
        update={"login_rate_limit": login_limit, "write_rate_limit": write_limit}
    )
    app = create_app(settings=settings, engine=eng)
    pw = app.state.container.password_service

    user_ids: dict[str, str] = {}
    with factory() as s:
        admin = bootstrap_initial_admin(
            s,
            username="admin_user",
            password=STRONG_PASS,
            password_service=pw,
            request_id="REQ-SEED-ADMIN",
        )
        user_ids["admin"] = admin.id
        mgr = create_user(
            s,
            actor=admin,
            username="manager_user",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=pw,
            request_id="REQ-SEED-MGR",
        )
        user_ids["manager"] = mgr.id
        mgr2 = create_user(
            s,
            actor=admin,
            username="manager_two",
            password=STRONG_PASS,
            role=UserRole.SUPPLY_MANAGER,
            assigned_facility_id=None,
            password_service=pw,
            request_id="REQ-SEED-MGR2",
        )
        user_ids["manager2"] = mgr2.id
        pharm_a = create_user(
            s,
            actor=admin,
            username="pharm_fac_a",
            password=STRONG_PASS,
            role=UserRole.PHARMACIST,
            assigned_facility_id="FAC-RECV",
            password_service=pw,
            request_id="REQ-SEED-PA",
        )
        user_ids["pharm_recv"] = pharm_a.id
        pharm_b = create_user(
            s,
            actor=admin,
            username="pharm_other",
            password=STRONG_PASS,
            role=UserRole.PHARMACIST,
            assigned_facility_id="FAC-OTHER",
            password_service=pw,
            request_id="REQ-SEED-PB",
        )
        user_ids["pharm_other"] = pharm_b.id
        viewer = create_user(
            s,
            actor=admin,
            username="viewer_user",
            password=STRONG_PASS,
            role=UserRole.VIEWER,
            assigned_facility_id=None,
            password_service=pw,
            request_id="REQ-SEED-VW",
        )
        user_ids["viewer"] = viewer.id

    client = TestClient(app, base_url="http://testserver")
    return app, client, eng, factory, user_ids


def login_client(client: TestClient, username: str, password: str = STRONG_PASS) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": "http://testserver"},
    )
    assert resp.status_code == 200, resp.text
    csrf_resp = client.get("/api/v1/auth/csrf")
    assert csrf_resp.status_code == 200
    return str(csrf_resp.json()["data"]["csrf_token"])


def seed_transfer_and_state(
    session: Session,
    *,
    donor_qty: int = 200,
    recv_qty: int = 30,
    proposal_qty: int = 40,
    donor_expiry_days: int = 90,
) -> WorkflowRecord:
    as_of = AS_OF
    session.add(
        SimulatedOperationalState(
            state_id=f"ST-DONOR-{secrets.token_hex(4)}",
            facility_id="FAC-DONOR",
            medicine_id="MED-1",
            batch_id="B-DONOR-1",
            quantity=donor_qty,
            expiry_date=as_of + datetime.timedelta(days=donor_expiry_days),
            as_of_date=as_of,
            daily_demand=5.0,
            safety_stock_units=10,
            protection_horizon_days=14,
            target_cover_days=14,
            min_shelf_life_days=14,
        )
    )
    session.add(
        SimulatedOperationalState(
            state_id=f"ST-RECV-{secrets.token_hex(4)}",
            facility_id="FAC-RECV",
            medicine_id="MED-1",
            batch_id="B-RECV-1",
            quantity=recv_qty,
            expiry_date=as_of + datetime.timedelta(days=120),
            as_of_date=as_of,
            daily_demand=10.0,
            safety_stock_units=15,
            protection_horizon_days=14,
            target_cover_days=14,
            min_shelf_life_days=14,
        )
    )
    prop = make_transfer_proposal(
        proposal_id=f"PROP-{secrets.token_hex(4).upper()}",
        quantity=proposal_qty,
    )
    wf = register_transfer_proposal_workflow(session, proposal=prop)
    session.commit()
    return wf


def seed_procurement_and_state(
    session: Session,
    *,
    usable_stock: int = 30,
    medicine_id: str = "MED-PRC",
) -> WorkflowRecord:
    sug, _, _ = make_procurement_suggestion(
        medicine_id=medicine_id, usable_stock=usable_stock, with_proposal=False
    )
    session.add(
        SimulatedOperationalState(
            state_id=f"ST-PRC-{secrets.token_hex(4)}",
            facility_id=sug.facility_id,
            medicine_id=sug.medicine_id,
            batch_id="B1",
            quantity=usable_stock,
            expiry_date=AS_OF + datetime.timedelta(days=120),
            as_of_date=AS_OF,
            daily_demand=10.0,
            safety_stock_units=sug.safety_stock or 7,
            protection_horizon_days=14,
            target_cover_days=14,
            min_shelf_life_days=14,
        )
    )
    sup = SupplierOption(
        supplier_id="SUP-1",
        supplier_name="Primary Pharma",
        medicine_id=sug.medicine_id,
        lead_time_days=4,
        minimum_order_quantity=20,
        order_multiple=10,
        minimum_shelf_life_on_delivery=180,
    )
    wf = register_procurement_suggestion_workflow(session, suggestion=sug, supplier=sup)
    session.commit()
    return wf
