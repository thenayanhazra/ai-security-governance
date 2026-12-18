# Kubernetes Kyverno admission policy for AI agent workloads

A starter [Kyverno](https://kyverno.io/) `ClusterPolicy` (`agent-workload-policy.yaml`) that enforces AI governance inventory metadata and container sandbox hardening on Kubernetes pods carrying `ai-governance/workload: "agent"`.

## Controls enforced

- **[INV-01](../../framework/control-catalogue.md#inv-01) & [INV-02](../../framework/control-catalogue.md#inv-02):** rejects AI agent pods that omit `ai-governance/inventory-id` or declare an invalid `ai-governance/tier` (must be `"0"`, `"1"`, `"2"`, or `"3"`). Supports [GOV-01](../../framework/control-catalogue.md#gov-01) accountability and [KRI-01](../../board/kri-library.md) inventory coverage.
- **[ACT-03](../../framework/control-catalogue.md#act-03) & [IAM-01](../../framework/control-catalogue.md#iam-01):** enforces sandboxed execution on every container and initContainer:
  - `securityContext.runAsNonRoot: true`
  - `securityContext.readOnlyRootFilesystem: true`
  - `securityContext.allowPrivilegeEscalation: false`
  - `securityContext.capabilities.drop: ["ALL"]`

## Applying and testing

```bash
# Dry-run against a deployment manifest locally with the Kyverno CLI
kyverno apply examples/kyverno/agent-workload-policy.yaml --resource my-agent-pod.yaml

# Enforce in cluster
kubectl apply -f examples/kyverno/agent-workload-policy.yaml
```

### Example compliant pod labels and security context

```yaml
metadata:
  labels:
    ai-governance/workload: "agent"
    ai-governance/tier: "2"
    ai-governance/inventory-id: "AI-0042"
spec:
  securityContext:
    runAsNonRoot: true
  containers:
    - name: agent-runtime
      image: ghcr.io/example/support-agent:1.4.2
      securityContext:
        runAsNonRoot: true
        readOnlyRootFilesystem: true
        allowPrivilegeEscalation: false
        capabilities:
          drop:
            - ALL
```
