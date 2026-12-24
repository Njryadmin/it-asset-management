"""Global search endpoint: permission gating, data scope and result mapping."""
from __future__ import annotations

from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.endpoints import search
from app.core.rbac import PermissionContext
from app.models.models import (
    Asset,
    AssetStatus,
    Department,
    PurchaseRequest,
    PurchaseRequestStatus,
    Supplier,
    User,
)


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #
class _Scalars:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)


class _Result:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)

    def scalars(self):
        return _Scalars(self._rows)


class _Nested:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeSession:
    def __init__(self, execute_results=None, errors=None):
        self.execute_results = list(execute_results or [])
        self.errors = list(errors or [])  # exceptions raised in call order (None = ok)
        self.execute_calls = []

    async def execute(self, stmt, *args, **kwargs):
        self.execute_calls.append(stmt)
        if self.errors:
            error = self.errors.pop(0)
            if error is not None:
                raise error
        return _Result(self.execute_results.pop(0) if self.execute_results else [])

    def begin_nested(self):
        return _Nested(self)


def make_ctx(*permissions, unrestricted=True, user_id=1, department_ids=()) -> PermissionContext:
    return PermissionContext(
        user_id=user_id,
        is_superuser=False,
        roles=(),
        permissions=frozenset(permissions),
        unrestricted=unrestricted,
        department_ids=frozenset(department_ids),
    )


def sql_of(stmt) -> str:
    return str(stmt.compile(compile_kwargs={"literal_binds": True}))


def by_type(groups: list[dict]) -> dict:
    return {group["type"]: group for group in groups}


ALL_READ = (
    "assets:read",
    "purchases:read",
    "suppliers:read",
    "departments:read",
    "users:read",
)


# --------------------------------------------------------------------------- #
# Wildcard escaping
# --------------------------------------------------------------------------- #
def test_escape_like_neutralises_wildcards():
    assert search._escape_like("50%_a\\b") == "50\\%\\_a\\\\b"
    assert search._pattern("mac") == "%mac%"
    assert search._pattern("100%") == "%100\\%%"


# --------------------------------------------------------------------------- #
# Permission gating
# --------------------------------------------------------------------------- #
async def test_short_queries_return_empty_items_without_querying():
    session = FakeSession()
    groups = await search.global_search(q="m", limit=10, db=session, ctx=make_ctx(*ALL_READ))
    assert [group["type"] for group in groups] == [
        "assets", "purchases", "suppliers", "departments", "users",
    ]
    assert all(group["items"] == [] for group in groups)
    assert session.execute_calls == []

    whitespace = FakeSession()
    groups2 = await search.global_search(q="   ", limit=10, db=whitespace, ctx=make_ctx(*ALL_READ))
    assert all(group["items"] == [] for group in groups2)
    assert whitespace.execute_calls == []


async def test_groups_without_permission_are_absent():
    session = FakeSession()
    ctx = make_ctx("assets:read", unrestricted=True)

    groups = await search.global_search(q="mac", limit=10, db=session, ctx=ctx)
    assert groups == [{"type": "assets", "items": []}]
    assert len(session.execute_calls) == 1  # only the assets query ran


async def test_only_permitted_groups_are_queried():
    session = FakeSession(execute_results=[[Supplier(id=3, name="联想官方")]])
    ctx = make_ctx("suppliers:read", unrestricted=True)

    groups = await search.global_search(q="联想", limit=10, db=session, ctx=ctx)
    assert [group["type"] for group in groups] == ["suppliers"]
    assert groups[0]["items"] == [{"id": 3, "name": "联想官方"}]
    assert len(session.execute_calls) == 1


async def test_callers_without_any_read_permission_get_no_groups():
    session = FakeSession()
    groups = await search.global_search(q="mac", limit=10, db=session, ctx=make_ctx())
    assert groups == []
    assert session.execute_calls == []


# --------------------------------------------------------------------------- #
# Result mapping
# --------------------------------------------------------------------------- #
async def test_all_groups_map_rows_to_camel_case():
    asset = Asset(
        id=1,
        name="MacBook Pro 14",
        asset_code="IT-0001",
        status=AssetStatus.IN_USE,
        department_id=2,
    )
    purchase = PurchaseRequest(
        id=5,
        title="采购 MacBook",
        status=PurchaseRequestStatus.PENDING,
        requester_id=1,
    )
    supplier = Supplier(id=3, name="联想官方旗舰店")
    department = Department(id=2, name="技术部")
    user = User(id=4, username="zhangsan", full_name="张三")

    session = FakeSession(
        execute_results=[
            [(asset, "技术部")],
            [purchase],
            [supplier],
            [department],
            [user],
        ]
    )
    groups = by_type(
        await search.global_search(q="mac", limit=10, db=session, ctx=make_ctx(*ALL_READ))
    )
    assert groups["assets"]["items"] == [
        {
            "id": 1,
            "assetCode": "IT-0001",
            "name": "MacBook Pro 14",
            "status": "in_use",
            "departmentName": "技术部",
        }
    ]
    assert groups["purchases"]["items"] == [{"id": 5, "title": "采购 MacBook", "status": "pending"}]
    assert groups["suppliers"]["items"] == [{"id": 3, "name": "联想官方旗舰店"}]
    assert groups["departments"]["items"] == [{"id": 2, "name": "技术部"}]
    assert groups["users"]["items"] == [{"id": 4, "username": "zhangsan", "fullName": "张三"}]


async def test_every_group_keeps_data_identifiers_in_values():
    """Keys are camelCase only: the response interceptor rewrites snake_case keys."""
    session = FakeSession(
        execute_results=[
            [(Asset(id=1, name="A", asset_code="IT-1", status=AssetStatus.IDLE), None)],
            [PurchaseRequest(id=2, title="T", status=PurchaseRequestStatus.DRAFT, requester_id=1)],
            [Supplier(id=3, name="S")],
            [Department(id=4, name="D")],
            [User(id=5, username="u", full_name=None)],
        ]
    )
    groups = await search.global_search(q="x1", limit=10, db=session, ctx=make_ctx(*ALL_READ))
    for group in groups:
        assert set(group) == {"type", "items"}
        assert "_" not in group["type"]
        for item in group["items"]:
            assert all("_" not in key for key in item)


# --------------------------------------------------------------------------- #
# Data scope and error isolation
# --------------------------------------------------------------------------- #
async def test_scoped_assets_query_is_filtered_by_department_scope():
    asset = Asset(
        id=1, name="MacBook", asset_code="IT-1", status=AssetStatus.IN_USE, department_id=7
    )
    # first execute = department tree expansion, second = the assets search
    session = FakeSession(execute_results=[[(2,), (7,)], [(asset, "技术部")]])
    ctx = make_ctx("assets:read", unrestricted=False, user_id=9, department_ids={2})

    groups = await search.global_search(q="mac", limit=10, db=session, ctx=ctx)
    assert groups[0]["items"][0]["departmentName"] == "技术部"
    assets_sql = sql_of(session.execute_calls[1])
    assert "assets.department_id IN" in assets_sql


async def test_scoped_caller_without_departments_sees_nothing():
    session = FakeSession(execute_results=[[]])
    ctx = make_ctx("assets:read", unrestricted=False, user_id=9, department_ids=())
    groups = await search.global_search(q="mac", limit=10, db=session, ctx=ctx)
    assert groups == [{"type": "assets", "items": []}]
    assert "false" in sql_of(session.execute_calls[0]).lower()


async def test_non_privileged_purchases_are_limited_to_own_requests():
    purchase = PurchaseRequest(
        id=5, title="采购 MacBook", status=PurchaseRequestStatus.DRAFT, requester_id=42
    )
    session = FakeSession(execute_results=[[purchase]])
    ctx = make_ctx("purchases:read", unrestricted=False, user_id=42)

    groups = await search.global_search(q="mac", limit=10, db=session, ctx=ctx)
    assert groups[0]["type"] == "purchases"
    assert groups[0]["items"][0]["id"] == 5
    assert "purchase_requests.requester_id" in sql_of(session.execute_calls[0])


async def test_a_failing_group_yields_empty_items_and_does_not_break_the_others():
    session = FakeSession(
        execute_results=[[Supplier(id=3, name="联想官方")]],
        errors=[SQLAlchemyError("relation does not exist"), None],
    )
    ctx = make_ctx("assets:read", "suppliers:read", unrestricted=True)

    groups = by_type(await search.global_search(q="联想", limit=10, db=session, ctx=ctx))
    assert groups["assets"]["items"] == []
    assert groups["suppliers"]["items"] == [{"id": 3, "name": "联想官方"}]


async def test_limit_is_forwarded_to_every_query():
    session = FakeSession()
    ctx = make_ctx(*ALL_READ, unrestricted=True)
    await search.global_search(q="mac", limit=3, db=session, ctx=ctx)
    assert len(session.execute_calls) == 5
    for stmt in session.execute_calls:
        assert "LIMIT" in sql_of(stmt)
