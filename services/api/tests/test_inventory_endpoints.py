import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine


# Allows this test module to run by itself without a Supabase connection string.
# Every inventory request below overrides get_db and uses the isolated SQLite engine.
os.environ.setdefault("SUPABASE_DATABASE_URL", "sqlite://")

from auth.dependencies import get_current_user  # noqa: E402
from inventory.database import get_db  # noqa: E402
from inventory.models import SKU, StockEntry, StockExit  # noqa: E402
from inventory.routers import inventory as inventory_routes  # noqa: E402
from main import app  # noqa: E402
from services.api.cache import app_cache  # noqa: E402


PRODUCT_LIST_FIELDS = {
    "id",
    "name",
    "sku",
    "client_name",
    "category",
    "warehouse",
    "current_stock",
}

ORDER_LIST_FIELDS = {
    "order_type",
    "id",
    "product_name",
    "product_sku",
    "quantity",
    "warehouse",
    "created_at",
    "user_uuid",
    "reference",
    "exit_type",
    "tracking_number",
}


@dataclass
class InventoryTestContext:
    client: TestClient
    engine: object


@pytest.fixture
def inventory_context(monkeypatch) -> Iterator[InventoryTestContext]:
    """Run inventory requests against a fresh in-memory SQLite database."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def override_get_db() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    def override_current_user() -> dict[str, str]:
        return {
            "id": "test-user-uuid",
            "role": "admin",
        }

    # Background telemetry is not part of these API/database tests. Replacing
    # the sender also guarantees that tests never make an external HTTP call.
    monkeypatch.setattr(
        inventory_routes,
        "track_server_event",
        lambda **kwargs: None,
    )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_current_user
    app_cache.clear()

    client = TestClient(app)

    try:
        yield InventoryTestContext(
            client=client,
            engine=engine,
        )
    finally:
        client.close()
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        app_cache.clear()
        engine.dispose()


def _create_product(
    context: InventoryTestContext,
    *,
    name: str = "Wireless Earbuds Pro",
    sku: str = "TEC-EAR-001",
    client_name: str = "SoundWave Electronics",
    category: str = "electronics",
    warehouse: str = "LA",
) -> SKU:
    with Session(context.engine) as session:
        product = SKU(
            name=name,
            sku=sku,
            client_name=client_name,
            category=category,
            warehouse=warehouse,
        )
        session.add(product)
        session.commit()
        session.refresh(product)
        session.expunge(product)
        return product


def _create_entry(
    context: InventoryTestContext,
    product: SKU,
    *,
    quantity: int,
    reference: str = "PO-TEST-001",
    created_at: datetime | None = None,
) -> StockEntry:
    with Session(context.engine) as session:
        entry = StockEntry(
            sku_id=product.id,
            quantity=quantity,
            reference=reference,
            warehouse=product.warehouse,
            created_at=created_at or datetime.now(timezone.utc),
            user_uuid="seed-user-uuid",
        )
        session.add(entry)
        session.commit()
        session.refresh(entry)
        session.expunge(entry)
        return entry


def _create_exit(
    context: InventoryTestContext,
    product: SKU,
    *,
    quantity: int,
    tracking_number: str = "1Z999TEST",
    created_at: datetime | None = None,
) -> StockExit:
    with Session(context.engine) as session:
        stock_exit = StockExit(
            sku_id=product.id,
            quantity=quantity,
            exit_type="dispatch",
            tracking_number=tracking_number,
            warehouse=product.warehouse,
            created_at=created_at or datetime.now(timezone.utc),
            user_uuid="seed-user-uuid",
        )
        session.add(stock_exit)
        session.commit()
        session.refresh(stock_exit)
        session.expunge(stock_exit)
        return stock_exit


def test_product_list_uses_focused_projection_and_derived_stock(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)
    _create_entry(inventory_context, product, quantity=30)
    _create_exit(inventory_context, product, quantity=7)

    response = inventory_context.client.get("/inventory/products")

    assert response.status_code == 200
    assert len(response.json()) == 1
    listed_product = response.json()[0]
    assert set(listed_product) == PRODUCT_LIST_FIELDS
    assert listed_product["current_stock"] == 23


def test_order_history_is_flattened_and_contains_no_nested_product(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)
    _create_entry(inventory_context, product, quantity=20)
    _create_exit(inventory_context, product, quantity=4)

    response = inventory_context.client.get("/inventory/orders")

    assert response.status_code == 200
    assert len(response.json()) == 2

    for order in response.json():
        assert set(order) == ORDER_LIST_FIELDS
        assert order["product_name"] == product.name
        assert order["product_sku"] == product.sku
        assert "sku" not in order
        assert "sku_id" not in order
        assert "client_name" not in order
        assert "category" not in order

    assert {order["order_type"] for order in response.json()} == {
        "inbound",
        "outbound",
    }


def test_inbound_order_increases_stock_and_records_authenticated_user(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)

    response = inventory_context.client.post(
        "/inventory/orders/inbound",
        json={
            "sku_id": product.id,
            "quantity": 30,
            "reference": "PO-TEST-002",
            "warehouse": "LA",
        },
    )

    assert response.status_code == 201
    assert response.json()["user_uuid"] == "test-user-uuid"

    product_response = inventory_context.client.get(
        f"/inventory/products/{product.id}"
    )
    assert product_response.status_code == 200
    assert product_response.json()["current_stock"] == 30


def test_outbound_order_decreases_stock(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)
    _create_entry(inventory_context, product, quantity=20)

    response = inventory_context.client.post(
        "/inventory/orders/outbound",
        json={
            "sku_id": product.id,
            "quantity": 7,
            "exit_type": "dispatch",
            "tracking_number": "1Z999OUTBOUND",
            "warehouse": "LA",
        },
    )

    assert response.status_code == 201
    assert response.json()["user_uuid"] == "test-user-uuid"

    product_response = inventory_context.client.get(
        f"/inventory/products/{product.id}"
    )
    assert product_response.status_code == 200
    assert product_response.json()["current_stock"] == 13


def test_outbound_order_invalidates_product_and_order_caches(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)
    _create_entry(inventory_context, product, quantity=20)

    products_response = inventory_context.client.get(
        "/inventory/products"
    )
    orders_response = inventory_context.client.get(
        "/inventory/orders"
    )

    assert products_response.status_code == 200
    assert orders_response.status_code == 200
    assert app_cache.get(
        inventory_routes.PRODUCTS_CACHE_KEY
    ) is not None
    assert app_cache.get(
        inventory_routes.ORDERS_CACHE_KEY
    ) is not None

    outbound_response = inventory_context.client.post(
        "/inventory/orders/outbound",
        json={
            "sku_id": product.id,
            "quantity": 7,
            "exit_type": "dispatch",
            "tracking_number": "1Z999CACHE",
            "warehouse": "LA",
        },
    )

    assert outbound_response.status_code == 201
    assert app_cache.get(
        inventory_routes.PRODUCTS_CACHE_KEY
    ) is None
    assert app_cache.get(
        inventory_routes.ORDERS_CACHE_KEY
    ) is None

    refreshed_orders = inventory_context.client.get(
        "/inventory/orders"
    )

    assert refreshed_orders.status_code == 200
    assert len(refreshed_orders.json()) == 2
    assert {
        order["order_type"]
        for order in refreshed_orders.json()
    } == {"inbound", "outbound"}


def test_outbound_order_cannot_exceed_available_stock(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)
    _create_entry(inventory_context, product, quantity=5)

    response = inventory_context.client.post(
        "/inventory/orders/outbound",
        json={
            "sku_id": product.id,
            "quantity": 6,
            "exit_type": "dispatch",
            "tracking_number": "1Z999TOOMANY",
            "warehouse": "LA",
        },
    )

    assert response.status_code == 400
    assert "Insufficient stock" in response.json()["detail"]

    product_response = inventory_context.client.get(
        f"/inventory/products/{product.id}"
    )
    assert product_response.json()["current_stock"] == 5


def test_direct_stock_edit_is_rejected_without_changing_stock(
    inventory_context: InventoryTestContext,
) -> None:
    product = _create_product(inventory_context)
    _create_entry(inventory_context, product, quantity=12)

    response = inventory_context.client.patch(
        f"/inventory/products/{product.id}/stock",
        json={
            "quantity": 100,
            "attempted_operation": "set",
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": (
            "Direct stock modification is not allowed. "
            "Stock can only be changed through inbound or outbound orders."
        )
    }

    product_response = inventory_context.client.get(
        f"/inventory/products/{product.id}"
    )
    assert product_response.json()["current_stock"] == 12
