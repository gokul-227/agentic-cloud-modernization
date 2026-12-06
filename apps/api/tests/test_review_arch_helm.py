"""Helm chart extraction: charts are parsed statically; templates are neutralised, never executed."""

from acf.domains.review.analyzers import arch_helm, architecture, infra
from acf.domains.review.analyzers.base import load_zip
from tests.test_review_analyzers import make_zip

CHART = {
    "deploy/shop/Chart.yaml": """
apiVersion: v2
name: shop
version: 0.1.0
dependencies:
  - name: postgresql
    version: 12.x
    repository: https://charts.bitnami.com/bitnami
    condition: postgresql.enabled
  - name: redis
    version: 17.x
    repository: https://charts.bitnami.com/bitnami
  - name: kafka
    version: 22.x
    repository: https://charts.bitnami.com/bitnami
    condition: kafka.enabled
""",
    "deploy/shop/values.yaml": """
replicaCount: 1
image:
  repository: ghcr.io/acme/shop
  tag: "1.2.3"
service:
  port: 8080
ingress:
  enabled: true
resources: {}
autoscaling:
  enabled: false
postgresql:
  enabled: true
kafka:
  enabled: false
""",
    "deploy/shop/templates/_helpers.tpl": '{{- define "shop.fullname" -}}{{ .Chart.Name }}{{- end }}',
    "deploy/shop/templates/deployment.yaml": """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ include "shop.fullname" . }}
  labels:
    {{- include "shop.labels" . | nindent 4 }}
spec:
  {{- if not .Values.autoscaling.enabled }}
  replicas: {{ .Values.replicaCount }}
  {{- end }}
  template:
    spec:
      containers:
        - name: {{ .Chart.Name }}
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}"
          ports:
            - containerPort: {{ .Values.service.port }}
          env:
            - name: DATABASE_URL
              value: {{ .Values.dbUrl | quote }}
          {{- with .Values.nodeSelector }}
          nodeSelector:
            {{- toYaml . | nindent 12 }}
          {{- end }}
          resources:
            {{- toYaml .Values.resources | nindent 12 }}
""",
    "deploy/shop/templates/service.yaml": """
apiVersion: v1
kind: Service
metadata:
  name: {{ include "shop.fullname" . }}
spec:
  ports:
    - port: {{ .Values.service.port }}
""",
    "deploy/shop/templates/ingress.yaml": """
{{- if .Values.ingress.enabled -}}
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {{ include "shop.fullname" . }}
spec:
  rules:
    - http:
        paths:
          - backend:
              service:
                name: {{ include "shop.fullname" . }}
{{- end }}
""",
    "deploy/shop/templates/hpa.yaml": """
{{- if .Values.autoscaling.enabled }}
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: shop
{{- end }}
""",
    "deploy/shop/charts/postgresql/Chart.yaml": "name: postgresql\nversion: 12.0.0\n",
}


def _graph(files):
    snap = load_zip(make_zip(files))
    return snap, architecture.extract(snap)


def test_helm_components_edges_and_values():
    _, g = _graph(CHART)
    nodes = {n["id"]: n for n in g["nodes"]}
    shop = nodes["shop"]
    assert shop["origin"] == "helm" and shop["kind"] == "service"
    assert shop["tech"] == "ghcr.io/acme/shop:1.2.3"
    assert shop["replicas"] == 1 and 8080 in shop["ports"]
    assert shop["healthcheck"] is False and shop["resource_limits"] is False and shop["pdb"] is False
    assert not shop.get("autoscaled")
    assert nodes["postgresql"]["kind"] == "database" and nodes["redis"]["kind"] == "cache"
    assert "kafka" not in nodes  # disabled by condition
    edges = {(e["source"], e["target"], e["basis"]) for e in g["edges"]}
    assert ("shop", "postgresql", "declared") in edges and ("shop", "redis", "declared") in edges
    assert ("ingress", "shop", "declared") in edges
    assert "deploy/shop/Chart.yaml" in g["sources"]


def test_helm_gap_findings():
    snap, g = _graph(CHART)
    rules = {f.rule_id for f in architecture.gaps(g, snap)}
    assert {"arch.helm-single-replica", "arch.helm-no-limits", "arch.helm-no-pdb"} <= rules
    # infra.py already reports iac.k8s-no-probes for this template text, so it is not repeated here
    assert "arch.helm-no-probes" not in rules
    assert "iac.k8s-no-probes" in {f.rule_id for f in infra.scan(snap)}


def test_healthy_chart_has_no_helm_gaps():
    files = dict(CHART)
    files["deploy/shop/values.yaml"] = (
        files["deploy/shop/values.yaml"]
        .replace("replicaCount: 1", "replicaCount: 3")
        .replace("resources: {}", "resources:\n  limits:\n    memory: 256Mi")
    )
    files["deploy/shop/templates/deployment.yaml"] = files["deploy/shop/templates/deployment.yaml"].replace(
        "          resources:",
        "          readinessProbe:\n            httpGet: {path: /healthz, port: 8080}\n          resources:",
    )
    files["deploy/shop/templates/pdb.yaml"] = (
        "apiVersion: policy/v1\nkind: PodDisruptionBudget\nmetadata:\n  name: shop\n"
    )
    snap, g = _graph(files)
    assert g["nodes"][0]["replicas"] == 3 or any(n["replicas"] == 3 for n in g["nodes"])
    assert not [f for f in architecture.gaps(g, snap) if f.rule_id.startswith("arch.helm-")]


def test_render_neutralises_templates():
    out = arch_helm.render(
        "{{/* comment */}}\n{{- if .Values.a }}\nx: {{ .Values.b }}\n{{- else }}\nx: no\n{{- end }}\n"
        'y: {{ lookup "v1" "Secret" "ns" "n" }}\n{{- range .Values.list }}\nz: 1\n{{- end }}\n',
        {"a": True, "b": 5},
        "c",
    )
    assert "x: 5" in out and "x: no" not in out and "comment" not in out
    assert f"y: {arch_helm.PLACEHOLDER}" in out and "{{" not in out


def test_dedup_with_plain_manifest_and_infra_rules():
    files = dict(CHART)
    # infra.py's text rule already flags this template for missing probes; helm must not repeat it
    files["deploy/shop/templates/deployment.yaml"] = files["deploy/shop/templates/deployment.yaml"].replace(
        "          resources:\n            {{- toYaml .Values.resources | nindent 12 }}\n", ""
    )
    snap, g = _graph(files)
    rules = {f.rule_id for f in architecture.gaps(g, snap)}
    assert "arch.helm-no-probes" not in rules and "arch.helm-no-limits" not in rules
