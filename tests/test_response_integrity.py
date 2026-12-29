"""Exercise target selection, response validation, and partial diagnostics."""

import pytest

from harbor_aiops.config import TargetConfig, load_config

TARGET = {"name": "lab", "host": "registry.test", "username": "robot"}


@pytest.mark.parametrize(
    "bad",
    [
        {"host": "host/path"},
        {"scheme": "ftp"},
        {"port": 0},
        {"timeout": 0},
        {"username": ""},
        {"scheme": "http"},
    ],
)
def test_invalid_configuration_is_rejected(bad):
    with pytest.raises(ValueError):
        TargetConfig(**{**TARGET, **bad})


def test_config_selection_and_missing_targets(tmp_path):
    import json

    path = tmp_path / "lab.yaml"
    with pytest.raises(FileNotFoundError):
        load_config(path)
    path.write_text("targets: invalid")
    with pytest.raises(ValueError):
        load_config(path)
    path.write_text("targets: []")
    with pytest.raises(ValueError):
        load_config(path).get_target()
    path.write_text(json.dumps({"targets": [TARGET, {**TARGET, "name": "other"}]}))
    cfg = load_config(path)
    assert cfg.get_target().name == "lab"
    assert cfg.get_target("other").name == "other"
    with pytest.raises(KeyError):
        cfg.get_target("unknown")


def _conn(handler):
    import httpx

    from harbor_aiops.connection import HarborConnection

    return HarborConnection(
        TargetConfig(**TARGET),
        client=httpx.Client(
            base_url="https://registry.test/api/v2.0/", transport=httpx.MockTransport(handler)
        ),
    )


@pytest.mark.parametrize("code", [302, 304, 206])
def test_redirect_or_partial_body_is_not_registry_evidence(code):
    import httpx

    from harbor_aiops.connection import HarborApiError
    from harbor_aiops.ops import registry

    def respond(req):
        assert req.method == "GET" and req.url.path in (
            "/api/v2.0/system/gc",
            "/api/v2.0/system/gc/1/log",
        )
        return httpx.Response(code, json=[], headers={"Location": "/login"})

    conn = _conn(respond)
    with pytest.raises(HarborApiError):
        registry.gc_history(conn)
    with pytest.raises(HarborApiError):
        registry.gc_log(conn, 1)


@pytest.mark.parametrize("health", [{}, {"status": None}, {"status": "unknown"}])
def test_health_cannot_be_inferred_from_http_200(health):
    import httpx

    from harbor_aiops.ops import registry

    paths = {
        "/health": health,
        "/systeminfo/volumes": {"storage": {"total": 100}},
        "/system/gc": [],
        "/replication/executions": [],
    }

    def handler(req):
        value = paths[req.url.path.removeprefix("/api/v2.0")]
        return httpx.Response(200, json=value)

    out = registry.diagnosis(_conn(handler))
    assert not out["complete"] and out["failedProbes"] == ["health"]
    assert out["probes"]["volumes"]["data"] == paths["/systeminfo/volumes"]


def test_short_history_window_is_disclosed():
    import httpx

    from harbor_aiops.ops import registry

    paths = {
        "/health": {"status": "healthy"},
        "/systeminfo/volumes": {"storage": {"total": 100}},
        "/system/gc": [{"id": 1}, {"id": 2}],
        "/replication/executions": [],
    }

    def handler(req):
        return httpx.Response(200, json=paths[req.url.path.removeprefix("/api/v2.0")])

    out = registry.diagnosis(_conn(handler), limit=1)
    assert not out["complete"] and out["truncatedProbes"] == ["garbageCollection"]
    assert not out["failedProbes"]


@pytest.mark.parametrize(
    "name,args,path",
    [
        ("statistics", (), "/statistics"),
        ("scan_metrics", (), "/scans/all/metrics"),
        ("project", ("app",), "/projects/app"),
        ("project_summary", ("app",), "/projects/app/summary"),
        ("artifact", ("p", "r", "tag"), "/projects/p/repositories/r/artifacts/tag"),
        (
            "vulnerabilities",
            ("p", "r", "tag"),
            "/projects/p/repositories/r/artifacts/tag/additions/vulnerabilities",
        ),
        ("replication_policy", (4,), "/replication/policies/4"),
        ("replication_execution", (2,), "/replication/executions/2"),
        ("health", (), "/health"),
        ("volumes", (), "/systeminfo/volumes"),
        ("retention_policy", (1,), "/retentions/1"),
        ("gc_execution", (3,), "/system/gc/3"),
    ],
)
def test_each_object_endpoint_checks_shape(name, args, path):
    import httpx

    from harbor_aiops.ops import registry

    def handler(req):
        assert req.method == "GET" and req.url.path == "/api/v2.0" + path
        return httpx.Response(200, json=[])

    with pytest.raises(ValueError, match="object"):
        getattr(registry, name)(_conn(handler), *args)


@pytest.mark.parametrize(
    "name,args",
    [
        ("replication_tasks", (0,)),
        ("retention_tasks", (0, 1)),
        ("retention_tasks", (1, -1)),
        ("replication_policy", (0,)),
        ("replication_execution", (-1,)),
        ("retention_policy", (0,)),
        ("retention_executions", (-1,)),
        ("gc_log", (0,)),
        ("gc_execution", (0,)),
        ("replication_task_log", (0, 1)),
        ("replication_task_log", (1, 0)),
        ("retention_task_log", (1, 2, 0)),
    ],
)
def test_invalid_resource_ids_are_rejected_before_request(name, args):
    from harbor_aiops.ops import registry

    with pytest.raises(ValueError, match="positive"):
        getattr(registry, name)(None, *args)


@pytest.mark.parametrize("bad", ["", "/team", "team/", "team//repo", "../app", "a/./b"])
def test_repository_path_is_a_valid_relative_name(bad):
    from harbor_aiops.connection import repository_segment

    with pytest.raises(ValueError):
        repository_segment(bad)


@pytest.mark.parametrize("bad", [{}, [None], [{}, {}, {}]])
def test_invalid_page_cannot_be_used_as_inventory(bad):
    import httpx

    from harbor_aiops.connection import HarborApiError
    from harbor_aiops.ops.registry import projects

    def handler(req):
        assert req.url.path.endswith("/projects") and req.url.params["page_size"] == "2"
        return httpx.Response(200, json=bad)

    with pytest.raises((HarborApiError, ValueError)):
        projects(_conn(handler), 1)


@pytest.mark.parametrize("action", ["create_tag", "delete_tag"])
@pytest.mark.parametrize("mode", ["invalid", "digest", "truncated", "conflict"])
def test_unproven_tag_state_cannot_reach_write(action, mode):
    import httpx

    from harbor_aiops.ops import writes

    calls = []

    def respond(req):
        calls.append(req.method)
        assert req.method == "GET"
        if req.url.path.endswith("/tags"):
            if mode == "truncated":
                page = int(req.url.params["page"])
                return httpx.Response(
                    200,
                    json=[
                        {
                            "name": "stable" if page == 1 and i == 0 else f"{page}-{i}",
                            "immutable": False,
                        }
                        for i in range(100)
                    ],
                )
            return httpx.Response(200, json=[{"name": "stable"}])
        if req.url.path.endswith("/stable") and mode == "conflict":
            return httpx.Response(200, json={"digest": "other"})
        assert req.url.path.endswith(("/v1", "/stable"))
        return httpx.Response(200, json={} if mode == "digest" else {"digest": "sha256:abcd"})

    name = "/bad" if mode == "invalid" else "stable"
    with pytest.raises(ValueError):
        getattr(writes, action)(_conn(respond), "p", "r", "v1", name)
    assert not set(calls) - {"GET"}
    if mode == "truncated":
        assert len(calls) >= 7


@pytest.mark.parametrize("after", [403, 200])
def test_create_tag_failed_verification_is_unknown(after):
    import httpx

    from harbor_aiops.ops.writes import create_tag

    calls = []

    def handler(req):
        if req.url.path.endswith("/v1"):
            return httpx.Response(200, json={"digest": "sha256:abc"})
        assert req.url.path.endswith("/tags")
        if req.method == "POST":
            calls.append(req.method)
            return httpx.Response(201)
        return httpx.Response(after if calls else 200, json=[])

    out = create_tag(_conn(handler), "p", "r", "v1", "test")
    assert calls == ["POST"] and out["outcomeUnknown"] and "created" not in out


@pytest.mark.parametrize("bad", ["projects", "/../x"])
def test_all_transports_reject_paths_outside_the_api(bad):
    conn = _conn(lambda req: pytest.fail("unexpected request"))
    with pytest.raises(ValueError):
        conn.get(bad)
    with pytest.raises(ValueError):
        conn.get_text(bad)
    with pytest.raises(ValueError):
        conn.write("POST", bad, expected_status=201)
    with pytest.raises(ValueError):
        conn.list("/projects", limit=0)


def test_missing_secret_and_explicit_environment_fallback(monkeypatch):
    from harbor_aiops import config

    monkeypatch.setattr(config, "has_store", lambda: False)
    monkeypatch.delenv("HARBOR_LAB_PASSWORD", raising=False)
    with pytest.raises(OSError):
        _ = TargetConfig(**TARGET).password
    monkeypatch.setenv("HARBOR_LAB_PASSWORD", "test")
    assert TargetConfig(**TARGET).password == "test"


@pytest.mark.parametrize("command", ["scan-artifact", "create-tag", "delete-tag"])
def test_previews_and_cancel_cannot_mutate_registry(command, monkeypatch, tmp_path):
    import httpx
    from typer.testing import CliRunner

    from harbor_aiops.cli import app
    from harbor_aiops.governance.audit import reset_engine
    from harbor_aiops.mcp_server.tools import writes

    seen = []

    def handler(req):
        seen.append(req.method)
        assert req.method == "GET"
        if req.url.path.endswith("/tags"):
            tags = [{"name": "stable", "immutable": False}] if command == "delete-tag" else []
            return httpx.Response(200, json=tags)
        assert req.url.path.endswith(("/v1", "/stable"))
        return httpx.Response(200, json={"digest": "sha256:xyz"})

    monkeypatch.setenv("HARBOR_AIOPS_HOME", str(tmp_path))
    monkeypatch.setattr(writes, "_get_connection", lambda target=None: _conn(handler))
    reset_engine()
    try:
        args = [command, "p", "r", "v1"]
        if command != "scan-artifact":
            args.append("stable")
        result = CliRunner().invoke(app, [*args, "--dry-run"])
        assert result.exit_code == 0 and "dryRun" in result.output, result.output
        assert set(seen) == {"GET"}
        count = len(seen)
        assert CliRunner().invoke(app, args, input="y\nn\n").exit_code != 0
        assert len(seen) == count
    finally:
        reset_engine()


@pytest.mark.parametrize(
    "operation,expected", [("GET", "HarborApiError"), ("POST", "HarborWriteUncertainError")]
)
@pytest.mark.parametrize("error", ["ReadTimeout", "ConnectTimeout", "ConnectError", "ReadError"])
def test_transport_failure_semantics(operation, expected, error):
    import httpx

    from harbor_aiops.connection import HarborApiError

    def fail(req):
        assert req.method == operation
        raise getattr(httpx, error)("failure")

    conn = _conn(fail)
    with pytest.raises(HarborApiError) as result:
        if operation == "GET":
            conn.get("/projects")
        else:
            conn.write("POST", "/projects", expected_status=201)
    assert type(result.value).__name__ == (
        "HarborApiError" if error.startswith("Connect") else expected
    )


@pytest.mark.parametrize(
    "name,args,path",
    [
        ("project", ("app",), "/projects/app"),
        ("project_summary", ("app",), "/projects/app/summary"),
        (
            "vulnerabilities",
            ("p", "r", "tag"),
            "/projects/p/repositories/r/artifacts/tag/additions/vulnerabilities",
        ),
        ("replication_policy", (4,), "/replication/policies/4"),
        ("replication_execution", (2,), "/replication/executions/2"),
        ("retention_policy", (1,), "/retentions/1"),
        ("gc_execution", (3,), "/system/gc/3"),
        ("retention_tasks", (1, 2), "/retentions/1/executions/2/tasks"),
        ("retention_executions", (1,), "/retentions/1/executions"),
        ("replication_tasks", (3,), "/replication/executions/3/tasks"),
        ("replication_task_log", (3, 4), "/replication/executions/3/tasks/4/log"),
        ("retention_task_log", (1, 2, 3), "/retentions/1/executions/2/tasks/3"),
    ],
)
def test_authorized_registry_reads_preserve_real_results(name, args, path):
    import httpx

    from harbor_aiops.ops import registry

    payload = {"id": 1}
    is_list = name.endswith(("_tasks", "_executions"))

    def handler(req):
        assert req.method == "GET" and req.url.path == "/api/v2.0" + path
        if name.endswith("_log"):
            return httpx.Response(200, text="finished")
        return httpx.Response(200, json=[payload] if is_list else payload)

    data = getattr(registry, name)(_conn(handler), *args)
    if name.endswith("_log"):
        assert data == {"text": "finished", "truncated": False}
    elif is_list:
        assert data["items"] == [payload] and data["truncated"] is False
    else:
        assert data == payload


@pytest.mark.parametrize("names", [[], ["stable", "stable"]])
def test_delete_requires_a_unique_tag(names):
    import httpx

    from harbor_aiops.ops import writes

    def handler(req):
        assert req.method == "GET"
        if req.url.path.endswith("/tags"):
            return httpx.Response(200, json=[{"name": n, "immutable": False} for n in names])
        assert req.url.path.endswith(("/v1", "/stable"))
        return httpx.Response(200, json={"digest": "sha256:abc"})

    with pytest.raises(ValueError, match="exactly one"):
        writes.delete_tag(_conn(handler), "p", "r", "v1", "stable")
