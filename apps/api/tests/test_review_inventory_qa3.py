"""QA round 3: framework/version detection, data stores from the graph, Helm/Kustomize IaC, graph fixes
(Spring profiles, k8s service bindings, Procfile merge, search nodes, protocols), env-file severity and
multi-ecosystem OSV coverage."""

from __future__ import annotations

import json

import httpx

from acf.domains.review.analyzers import architecture, dependencies, inventory
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip


def snap(files: dict[str, str]):
    return load_zip(make_zip(files))


def test_frameworks_and_versions_from_manifests():
    s = snap(
        {
            "requirements/base.txt": "Django>=6.0,<6.1\nwagtail>=8.1,<8.2\n",
            "Gemfile": 'gem "rails", "~> 8.1.2"\n',
            "Gemfile.lock": "GEM\n  remote: https://rubygems.org/\n  specs:\n    rails (8.1.4)\n\nPLATFORMS\n  ruby\n",
            "web/package.json": json.dumps({"dependencies": {"next": "15.1.5", "@prisma/client": "6.3.0"}}),
            "pom.xml": "<project><parent><groupId>org.springframework.boot</groupId>"
            "<artifactId>spring-boot-starter-parent</artifactId><version>4.2.0</version></parent></project>",
            "Api/Api.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup>'
            "<TargetFramework>net8.0</TargetFramework></PropertyGroup></Project>",
            "go.mod": "module x\n\nrequire (\n\tgithub.com/go-chi/chi/v5 v5.1.0\n\tgithub.com/labstack/echo/v4 v4.12.0\n)\n",  # noqa: E501
            "main.go": 'package main\nimport "net/http"\nfunc main() { http.ListenAndServe(":8080", nil) }\n',
        }
    )
    fw, versions = inventory.detect_frameworks(s)
    for name in ("Django", "Wagtail", "Rails", "Next.js", "Prisma", "Spring Boot", "ASP.NET Core", "chi", "Echo"):
        assert name in fw, name
    assert "net/http" in fw
    assert versions["Rails"] == "8.1.4"  # the lock file wins over the Gemfile range
    assert versions["Spring Boot"] == "4.2.0" and versions["ASP.NET Core"] == "8.0" and versions["Django"] == "6.0"


def test_iac_tools_include_helm_and_kustomize():
    prof = inventory.profile(
        snap({"charts/app/Chart.yaml": "name: app\n", "deploy/kustomization.yaml": "resources: []\n"})
    )
    assert prof["has_iac"] and prof["iac_tools"] == ["Helm", "Kustomize"]


def test_datastores_from_graph_and_sqlserver_image():
    s = snap(
        {
            "docker-compose.yml": "services:\n  api:\n    build: .\n    depends_on: [sqlserver]\n"
            "  sqlserver:\n    image: mcr.microsoft.com/azure-sql-edge\n",
            "Dockerfile": "FROM mcr.microsoft.com/dotnet/aspnet:8.0\n",
        }
    )
    prof = inventory.profile(s)
    g = architecture.extract(s)
    inventory.merge_graph(prof, g)
    db = next(n for n in g["nodes"] if n["id"] == "sqlserver")
    assert db["kind"] == "database" and db["tech"] == "SQL Server" and db["stateful"]
    assert "SQL Server" in prof["datastores"]
    assert g["edges"][0]["protocol"] == "sql"


def test_spring_profiles_k8s_binding_and_h2():
    s = snap(
        {
            "build.gradle": "dependencies {\n  runtimeOnly 'com.h2database:h2'\n  runtimeOnly 'com.mysql:mysql-connector-j'\n"  # noqa: E501
            "  runtimeOnly 'org.postgresql:postgresql'\n}\n",
            "src/main/resources/application.properties": "database=h2\n",
            "src/main/resources/application-mysql.properties": "spring.datasource.url=jdbc:mysql://localhost/x\n",
            "src/main/resources/application-postgres.properties": "spring.datasource.url=jdbc:postgresql://localhost/x\n",
            "docker-compose.yml": "services:\n  mysql:\n    image: mysql:9\n  postgres:\n    image: postgres:17\n",
            "k8s/db.yml": "apiVersion: v1\nkind: Secret\nmetadata:\n  name: demo-db\nstringData:\n  host: demo-db\n---\n"  # noqa: E501
            "apiVersion: v1\nkind: Service\nmetadata:\n  name: demo-db\nspec:\n  selector:\n    app: demo-db\n---\n"
            "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: demo-db\nspec:\n  template:\n    metadata:\n"
            "      labels:\n        app: demo-db\n    spec:\n      containers:\n        - image: postgres:17\n",
            "k8s/app.yml": "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: petclinic\nspec:\n  template:\n"
            "    spec:\n      containers:\n        - image: example/petclinic\n          env:\n"
            "            - name: SPRING_PROFILES_ACTIVE\n              value: postgres\n      volumes:\n"
            "        - name: binding\n          projected:\n            sources:\n              - secret:\n"
            "                  name: demo-db\n",
        }
    )
    g = architecture.extract(s)
    nodes = {n["id"]: n for n in g["nodes"]}
    edges = {(e["source"], e["target"]): e for e in g["edges"]}
    assert edges[("petclinic", "demo_db")]["basis"] == "declared"
    assert edges[("petclinic", "mysql")]["kind"] == "alternative" and edges[("petclinic", "mysql")]["alternative"]
    assert edges[("petclinic", "postgres")]["kind"] == "alternative"  # Compose copy of the active profile
    assert edges[("petclinic", "h2_embedded")]["kind"] == "alternative"  # k8s runs the postgres profile
    assert nodes["mysql"]["profile"] == "mysql" and "postgres" in nodes["mysql"]["alternatives"]
    h2 = next(n for n in g["nodes"] if n["tech"] == "H2")
    assert h2["embedded"] and not h2["stateful"] and h2["default_profile"] and h2["profile"] == "default"
    assert not [f for f in architecture.gaps(g, s) if f.rule_id == "arch.no-db-backup" and "H2" in f.description]


def test_procfile_merges_with_compose_and_search_node():
    s = snap(
        {
            "docker-compose.yml": "services:\n  app:\n    build: .\n",
            "Dockerfile": 'FROM python:3.12\nCMD ["uwsgi", "/code/etc/uwsgi.ini"]\n',
            "Procfile": "web: uwsgi ./etc/uwsgi.ini\n",
            "requirements.txt": "django==5.0\nelasticsearch==5.5.3\n",
        }
    )
    g = architecture.extract(s)
    ids = {n["id"] for n in g["nodes"]}
    assert "web" not in ids and "app" in ids
    search = next(n for n in g["nodes"] if n["kind"] == "search")
    assert any(e["target"] == search["id"] and e["protocol"] == "http" for e in g["edges"])


def test_env_file_without_secrets_is_low():
    plain = snap({".env": "TIMES=10\n"})
    f = [x for x in architecture.gaps(architecture.extract(plain), plain) if x.rule_id == "arch.env-committed"]
    assert f and f[0].severity == "low"
    token = "q8Zr" + "T4vLx9" + "Wm2Kp7" + "Yd3Nh6"
    secret = snap({".env": f"API_SECRET_KEY={token}\n"})
    f = [x for x in architecture.gaps(architecture.extract(secret), secret) if x.rule_id == "arch.env-committed"]
    assert f and f[0].severity == "high"


def test_collect_covers_all_ecosystems_and_reports_gaps():
    s = snap(
        {
            "py/poetry.lock": '[[package]]\nname = "Flask"\nversion = "2.0.0"\n',
            "uv/uv.lock": '[[package]]\nname = "app"\nversion = "0.1"\nsource = { editable = "." }\n\n'
            '[[package]]\nname = "requests"\nversion = "2.31.0"\n',
            "pl/Pipfile.lock": json.dumps({"default": {"django": {"version": "==4.2.0"}}}),
            "java/pom.xml": "<project><properties><x.version>1.2.3</x.version></properties><dependencies>"
            "<dependency><groupId>g</groupId><artifactId>a</artifactId><version>${x.version}</version></dependency>"
            "<dependency><groupId>g</groupId><artifactId>managed</artifactId></dependency></dependencies></project>",
            "gr/gradle.lockfile": "com.x:y:1.0.0=runtimeClasspath\n",
            "rb/Gemfile.lock": "GEM\n  specs:\n    nokogiri (1.16.0-x86_64-linux)\n\nPLATFORMS\n",
            "net/packages.lock.json": json.dumps(
                {"dependencies": {"net8.0": {"Newtonsoft.Json": {"resolved": "13.0.1"}}}}
            ),
            "net2/App.csproj": '<Project><ItemGroup><PackageReference Include="Serilog" Version="3.1.0" />'
            "</ItemGroup></Project>",
            "go/go.sum": "github.com/a/b v1.0.0 h1:x=\ngithub.com/a/b v1.0.0/go.mod h1:y=\n",
            "rails/Gemfile": 'gem "rails", "~> 8.1"\n',
        }
    )
    got = {(e, n, v) for e, n, v, _ in dependencies.collect(s)}
    assert {
        ("PyPI", "flask", "2.0.0"),
        ("PyPI", "requests", "2.31.0"),
        ("PyPI", "django", "4.2.0"),
        ("Maven", "g:a", "1.2.3"),
        ("Maven", "com.x:y", "1.0.0"),
        ("RubyGems", "nokogiri", "1.16.0"),
        ("NuGet", "newtonsoft.json", "13.0.1"),
        ("NuGet", "serilog", "3.1.0"),
        ("Go", "github.com/a/b", "1.0.0"),
    } <= got
    assert not any(n == "app" for _, n, _ in got)
    gaps = {g["path"]: g for g in dependencies.coverage_gaps(s)}
    assert "Gemfile.lock" in str(gaps["rails/Gemfile"]["reason"])
    assert gaps["java/pom.xml"]["partial"] and gaps["java/pom.xml"]["unchecked"] == 1


async def test_scan_reports_not_analysed_without_network_when_nothing_pinned():
    def handler(req: httpx.Request) -> httpx.Response:  # pragma: no cover - must not be called
        raise AssertionError("no OSV call expected")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        found, stats = await dependencies.scan(snap({"Gemfile": 'gem "rails", "~> 8.1"\n'}), c)
    assert found == [] and not stats["checked"]
    assert stats["not_analysed"][0]["ecosystem"] == "RubyGems"


async def test_scan_queries_osv_for_rubygems_and_nuget():
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/querybatch"):
            qs = json.loads(req.content)["queries"]
            seen.extend(q["package"]["ecosystem"] for q in qs)
            return httpx.Response(200, json={"results": [{} for _ in qs]})
        return httpx.Response(404)

    files = {
        "Gemfile.lock": "GEM\n  specs:\n    rack (2.0.0)\n\n",
        "packages.lock.json": json.dumps({"dependencies": {"net8.0": {"Foo": {"resolved": "1.0.0"}}}}),
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        _found, stats = await dependencies.scan(snap(files), c)
    assert stats["checked"] and set(seen) == {"RubyGems", "NuGet"}
    assert stats["ecosystems"] == {"NuGet": 1, "RubyGems": 1}
