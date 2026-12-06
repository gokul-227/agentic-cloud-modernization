"""Secret recall (C#/Go/Kotlin constants, compose env, connection strings), non-production paths, suppression
annotations, licence headers and .env secret detection. Secret-looking values are assembled at runtime."""

from __future__ import annotations

from acf.domains.review.analyzers import infra, quality, security, security_flow
from acf.domains.review.analyzers.base import (
    FileEntry,
    Snapshot,
    env_file_has_secrets,
    leading_header_end,
    nonprod_reason,
    suppressed_at,
)


def snap_of(files: dict[str, str]) -> Snapshot:
    s = Snapshot()
    for path, text in files.items():
        s.files[path] = FileEntry(path, len(text), text)
    return s


def findings(mod, files: dict[str, str]):  # type: ignore[no-untyped-def]
    return {f.rule_id: f for f in mod.scan(snap_of(files))}


def val() -> str:
    return "".join(["Kx", "9q", "Lr", "Tz", "4w", "Pm", "8v", "Ns", "Q2"])


def pw() -> str:
    return "".join(["@so", "meTh", "ing", "Cmplx", "9381"])


def test_csharp_const_secret_is_high_and_redacted() -> None:
    src = f'public static class C\n{{\n    public const string JWT_SECRET_KEY = "{val()}";\n}}\n'
    got = findings(security_flow, {"src/ApplicationCore/Constants/AuthorizationConstants.cs": src})
    f = got["flow.hardcoded-secret"]
    assert f.severity == "high"
    assert f.evidence[0]["line"] == 3 and val() not in str(f.evidence[0]["snippet"])


def test_go_kotlin_ts_constants() -> None:
    files = {
        "pkg/auth/key.go": f'package auth\n\nconst signingKey = "{val()}"\n',
        "app/src/main/kotlin/Cfg.kt": f'object Cfg {{\n    const val API_KEY = "{val()}"\n}}\n',
        "web/src/config.ts": f'export const CLIENT_SECRET = "{val()}";\n',
    }
    paths = {e["path"] for e in findings(security_flow, files)["flow.hardcoded-secret"].evidence}
    assert paths == set(files)


def test_key_naming_itself_is_not_a_secret() -> None:
    src = 'public static class P\n{\n    public static string ChangePassword => "ChangePassword";\n}\n'
    assert "flow.hardcoded-secret" not in findings(security_flow, {"src/Web/ManageNavPages.cs": src})


def test_compose_env_list_and_map_forms_are_low() -> None:
    compose = (
        "services:\n  db:\n    image: mssql\n    environment:\n"
        f"      - SA_PASSWORD={pw()}\n      - ACCEPT_EULA=Y\n"
        "  pg:\n    image: postgres\n    environment:\n"
        f"      POSTGRES_PASSWORD: {pw()}\n      POSTGRES_USER: app\n"
        "  ok:\n    environment:\n      - DB_PASSWORD=${DB_PASSWORD}\n"
    )
    f = findings(security_flow, {"docker-compose.yml": compose})["flow.hardcoded-secret-dev"]
    assert f.severity == "low"
    assert sorted(e["line"] for e in f.evidence) == [5, 10]
    assert all(pw() not in str(e["snippet"]) for e in f.evidence)


def test_connection_strings_in_appsettings_and_web_config() -> None:
    conn = f"Server=db;Database=app;User Id=sa;Password={pw()};"
    files = {
        "src/Web/appsettings.json": '{\n  "ConnectionStrings": {\n    "Main": "' + conn + '"\n  }\n}\n',
        "src/Web/appsettings.Docker.json": '{\n  "ConnectionStrings": {\n    "Main": "' + conn + '"\n  }\n}\n',
        "src/Legacy/Web.config": f'<add name="db" connectionString="Data Source=x;pwd={pw()}" />\n',
        "src/main/resources/application-dev.properties": f"spring.datasource.password={pw()}\n",
        "package.json": '{\n  "name": "x",\n  "config": {"tokenizer": "' + val() + '"}\n}\n',
    }
    got = findings(security_flow, files)
    cfg = {e["path"] for e in got["flow.hardcoded-secret-config"].evidence}
    dev = {e["path"] for e in got["flow.hardcoded-secret-dev"].evidence}
    assert cfg == {"src/Web/appsettings.json", "src/Legacy/Web.config"}
    assert dev == {"src/Web/appsettings.Docker.json", "src/main/resources/application-dev.properties"}
    assert got["flow.hardcoded-secret-config"].severity == "medium"
    assert all(pw() not in str(e["snippet"]) for f in got.values() for e in f.evidence)


def test_test_paths_are_skipped() -> None:
    key = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIE\n"
    secret = f'const password = "{pw()}"\n'
    files = {
        "pkg/token/key_test.go": secret,
        "testdata/server.key": key,
        "src/__tests__/a.ts": secret,
        "spec/x.spec.ts": secret,
        "app/migrations/0003.py": "for u in users:\n    x = User.objects.get(id=u)\n",
    }
    assert findings(security, files) == {}
    assert findings(security_flow, files) == {}


def test_nosec_annotation_downgrades_to_info() -> None:
    go = f'package token\n\nvar secretKey = "{val()}" //nolint:gosec\n'
    got = findings(security_flow, {"pkg/token/key.go": go})
    assert "flow.hardcoded-secret" not in got
    f = got["flow.hardcoded-secret-suppressed"]
    assert f.severity == "info" and f.evidence[0]["note"] == "suppressed by annotation"
    py = "import requests\nrequests.get(u, verify=False)  # nosec\n"
    got = findings(security, {"app/client.py": py})
    assert got["sec.tls-verify-off-suppressed"].severity == "info"
    assert "sec.tls-verify-off" not in got


def test_devcontainer_and_helm_hooks_skipped_by_infra() -> None:
    files = {
        ".devcontainer/Dockerfile": "FROM mcr.microsoft.com/devcontainers/base:ubuntu-24.04\nRUN apt-get update\n",
        "charts/app/templates/tests/test-connection.yaml": (
            "apiVersion: v1\nkind: Pod\nmetadata:\n  annotations:\n    helm.sh/hook: test\n"
            "spec:\n  containers:\n    - name: wget\n      image: busybox:1.36\n"
        ),
        "deploy/cron.yaml": (
            "apiVersion: batch/v1\nkind: CronJob\nspec:\n  jobTemplate:\n    spec:\n      template:\n        spec:\n"
            "          containers:\n            - name: x\n              image: x:1\n"
            "              resources:\n                limits: {cpu: 1}\n"
        ),
    }
    got = findings(infra, files)
    assert "iac.docker-root" not in got and "iac.k8s-no-limits" not in got and "iac.k8s-no-probes" not in got


def test_licence_headers_not_duplication() -> None:
    header = "/*\n * Copyright 2012-2025 the original author or authors.\n *\n" + "".join(
        f" * Licensed under the Apache License, Version 2.0 line {i} of the licence text here.\n" for i in range(12)
    )
    header += " */\n// SPDX-License-Identifier: Apache-2.0\n"
    files = {
        f"src/main/java/p/C{i}.java": header + f"package p;\n\nclass C{i} {{\n  int v = {i};\n}}\n" for i in range(5)
    }
    assert "qa.duplication" not in findings(quality, files)
    assert leading_header_end([*header.splitlines(), "package p;"]) == len(header.splitlines())


def test_helpers() -> None:
    assert nonprod_reason(".devcontainer/Dockerfile") == "devcontainer"
    assert nonprod_reason("blog/migrations/0001_initial.py") == "migration"
    assert nonprod_reason("pkg/api/http_test.go") == "test"
    assert nonprod_reason("charts/x/templates/hooks/job.yaml") == "helm-hook"
    assert nonprod_reason("src/main/java/p/Service.java") is None
    assert nonprod_reason("src/contest/app.py") is None
    assert suppressed_at("a\nb # NOSONAR\n", 2) and not suppressed_at("a\nb\n", 2)


def test_env_file_has_secrets() -> None:
    assert not env_file_has_secrets("TIMES=10\nPORT=8080\nDEBUG=true\nAPI_KEY=\n# SECRET=whatever\n")
    assert not env_file_has_secrets("DB_PASSWORD=changeme\nTOKEN=${TOKEN}\n")
    assert env_file_has_secrets(f"PORT=1\nSTRIPE_SECRET={val()}\n")
    assert env_file_has_secrets(f'DATABASE_URL="postgres://app:{val()}@db:5432/app"\n')
