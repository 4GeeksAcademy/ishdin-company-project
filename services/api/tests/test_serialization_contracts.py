import ast
import inspect
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute

from main import app


OPENAPI = app.openapi()
COMPONENTS = OPENAPI["components"]["schemas"]
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def _response_schema(
    method: str,
    path: str,
    status_code: int,
) -> dict[str, Any]:
    return OPENAPI["paths"][path][method]["responses"][str(status_code)][
        "content"
    ]["application/json"]["schema"]


def _component_name(schema: dict[str, Any]) -> str:
    reference = schema["$ref"]
    return reference.rsplit("/", maxsplit=1)[-1]


def _response_component(
    method: str,
    path: str,
    status_code: int,
    *,
    collection: bool = False,
) -> str:
    schema = _response_schema(method, path, status_code)
    if collection:
        schema = schema["items"]
    return _component_name(schema)


def _request_component(method: str, path: str) -> str:
    schema = OPENAPI["paths"][path][method]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    return _component_name(schema)


def _property_names(schema: Any, seen: set[str] | None = None) -> Iterator[str]:
    if seen is None:
        seen = set()

    if isinstance(schema, list):
        for item in schema:
            yield from _property_names(item, seen)
        return

    if not isinstance(schema, dict):
        return

    reference = schema.get("$ref")
    if reference:
        component_name = reference.rsplit("/", maxsplit=1)[-1]
        if component_name not in seen:
            seen.add(component_name)
            yield from _property_names(COMPONENTS[component_name], seen)
        return

    for property_name, property_schema in schema.get("properties", {}).items():
        yield property_name
        yield from _property_names(property_schema, seen)

    for keyword in ("items", "anyOf", "oneOf", "allOf", "additionalProperties"):
        if keyword in schema:
            yield from _property_names(schema[keyword], seen)


@pytest.mark.parametrize(
    ("path", "component", "expected_fields"),
    [
        (
            "/suppliers",
            "SupplierListItem",
            {
                "id",
                "name",
                "country",
                "categories",
                "rate_per_shipment",
                "currency",
                "status",
                "updated_at",
                "service_zone",
            },
        ),
        (
            "/api/incidents",
            "IncidentListItem",
            {
                "id",
                "title",
                "description",
                "category",
                "status",
                "origin",
                "branch",
                "created_at",
            },
        ),
        (
            "/users",
            "UserListItem",
            {"id", "email", "is_active", "role"},
        ),
        (
            "/inventory/products",
            "SKUListItem",
            {
                "id",
                "name",
                "sku",
                "client_name",
                "category",
                "warehouse",
                "current_stock",
            },
        ),
        (
            "/inventory/orders",
            "OrderResponse",
            {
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
            },
        ),
    ],
)
def test_collection_endpoints_use_focused_response_schemas(
    path: str,
    component: str,
    expected_fields: set[str],
) -> None:
    assert _response_component("get", path, 200, collection=True) == component
    assert set(COMPONENTS[component]["properties"]) == expected_fields


def test_health_endpoint_has_an_explicit_focused_schema() -> None:
    assert _response_component("get", "/health", 200) == "HealthResponse"
    assert set(COMPONENTS["HealthResponse"]["properties"]) == {"status"}


@pytest.mark.parametrize(
    ("method", "path", "request_model", "status_code", "response_model"),
    [
        ("post", "/suppliers", "SupplierCreate", 201, "SupplierResponse"),
        (
            "patch",
            "/suppliers/{supplier_id}/rate",
            "SupplierRateUpdate",
            200,
            "SupplierResponse",
        ),
        (
            "patch",
            "/suppliers/{supplier_id}/status",
            "SupplierStatusUpdate",
            200,
            "SupplierResponse",
        ),
        ("post", "/api/incidents", "IncidentCreate", 201, "IncidentResponse"),
        (
            "patch",
            "/api/incidents/{incident_id}/status",
            "IncidentStatusUpdate",
            200,
            "IncidentResponse",
        ),
        ("post", "/users", "UserCreate", 201, "MessageResponse"),
        ("put", "/users/{user_id}", "UserUpdate", 200, "UserResponse"),
        (
            "post",
            "/auth/forgot-password",
            "ForgotPasswordRequest",
            200,
            "MessageResponse",
        ),
        (
            "post",
            "/auth/reset-password",
            "ResetPasswordRequest",
            200,
            "MessageResponse",
        ),
        (
            "post",
            "/auth/change-password",
            "ChangePasswordRequest",
            200,
            "MessageResponse",
        ),
        ("put", "/profiles/me", "ProfileUpdate", 200, "ProfileResponse"),
        ("post", "/inventory/products", "SKUCreate", 201, "SKUResponse"),
        (
            "patch",
            "/inventory/products/{id}/stock",
            "DirectStockEditAttempt",
            409,
            "DirectStockEditRejectedResponse",
        ),
        (
            "post",
            "/inventory/products/{id}/audit",
            "InventoryAuditRequest",
            200,
            "InventoryAuditResponse",
        ),
        (
            "post",
            "/inventory/orders/inbound",
            "StockEntryCreate",
            201,
            "StockEntryResponse",
        ),
        (
            "post",
            "/inventory/orders/outbound",
            "StockExitCreate",
            201,
            "StockExitResponse",
        ),
        (
            "post",
            "/telemetry/events",
            "TelemetryBatch",
            200,
            "TelemetryReceipt",
        ),
    ],
)
def test_input_and_output_schemas_are_separate(
    method: str,
    path: str,
    request_model: str,
    status_code: int,
    response_model: str,
) -> None:
    assert _request_component(method, path) == request_model
    assert _response_component(method, path, status_code) == response_model
    assert request_model != response_model


def test_every_application_endpoint_declares_response_model_explicitly() -> None:
    failures: list[str] = []

    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue

        endpoint = inspect.unwrap(route.endpoint)
        source_path_value = inspect.getsourcefile(endpoint)
        assert source_path_value is not None
        source_path = Path(source_path_value)
        tree = ast.parse(source_path.read_text(encoding="utf-8"))

        function_nodes = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == endpoint.__name__
        ]
        assert len(function_nodes) == 1

        route_decorators = [
            decorator
            for decorator in function_nodes[0].decorator_list
            if isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr in HTTP_METHODS
        ]
        has_explicit_response_model = any(
            keyword.arg == "response_model"
            for decorator in route_decorators
            for keyword in decorator.keywords
        )

        if not has_explicit_response_model:
            methods = ",".join(sorted(route.methods or []))
            failures.append(f"{methods} {route.path}")

    assert failures == []


def test_success_responses_do_not_expose_passwords_or_internal_tokens() -> None:
    forbidden_fields = {
        "hashed_password",
        "password",
        "current_password",
        "new_password",
        "token",
        "token_version",
        "reset_token",
    }
    failures: list[str] = []

    for path, path_item in OPENAPI["paths"].items():
        for method, operation in path_item.items():
            if method not in HTTP_METHODS:
                continue

            for status_code, response in operation["responses"].items():
                if not status_code.startswith("2"):
                    continue

                schema = response.get("content", {}).get(
                    "application/json", {}
                ).get("schema")
                exposed_fields = set(_property_names(schema))
                exposed_forbidden = exposed_fields & forbidden_fields

                if exposed_forbidden:
                    failures.append(
                        f"{method.upper()} {path}: {sorted(exposed_forbidden)}"
                    )

    assert failures == []


@pytest.mark.parametrize(
    ("method", "path", "status_code"),
    [
        ("post", "/users", 201),
        ("post", "/auth/login", 200),
        ("post", "/auth/forgot-password", 200),
        ("post", "/auth/reset-password", 200),
    ],
)
def test_unauthenticated_auth_flows_do_not_echo_email(
    method: str,
    path: str,
    status_code: int,
) -> None:
    schema = _response_schema(method, path, status_code)
    assert "email" not in set(_property_names(schema))


def test_auth_me_may_return_authenticated_users_email() -> None:
    schema = _response_schema("get", "/auth/me", 200)
    assert "email" in set(_property_names(schema))


def test_non_json_and_empty_response_exceptions_are_documented() -> None:
    export_response = OPENAPI["paths"]["/api/incidents/results/export"]["get"][
        "responses"
    ]["200"]
    delete_response = OPENAPI["paths"]["/users/{user_id}"]["delete"][
        "responses"
    ]["204"]

    assert export_response.get("content", {}) == {}
    assert delete_response.get("content", {}) == {}
