# Cedar reference policy enforcement layer

A starter [Cedar](https://www.cedarpolicy.com/) policy set (`agent_policy.cedar`) written for AWS Bedrock AgentCore Policy and Amazon Verified Permissions, enforcing AI agent controls **outside the model** ([ACT-02](../../framework/control-catalogue.md#act-02)).

## Controls enforced

- **[IAM-01](../../framework/control-catalogue.md#iam-01) & [IAM-02](../../framework/control-catalogue.md#iam-02):** forbids tool execution under human/shared credentials or upstream token passthrough, and defaults agents to a **read-only scope** unless explicitly elevated.
- **[SUP-01](../../framework/control-catalogue.md#sup-01) & [SUP-02](../../framework/control-catalogue.md#sup-02):** blocks any tool call whose MCP namespace is not on the approved registry list or whose `definitionSha256` differs from the reviewed `approvedSha256` fingerprint (see [MCP fingerprinting](../mcp-fingerprint/README.md)).
- **[ACT-01](../../framework/control-catalogue.md#act-01) & [HUM-02](../../framework/control-catalogue.md#hum-02):** enforces an explicit `forbid` on destructive tools unless `humanApprovalGranted` is true, `approvalParamsSha256` matches `toolParamsSha256`, and the review lasted at least 3 seconds (directly mitigating [KRI-07](../../board/kri-library.md) rubber-stamping).
- **[ACT-02](../../framework/control-catalogue.md#act-02):** enforces per-agent namespace and autonomous allow-lists outside the LLM prompt.

## Evaluating with the Cedar CLI

```bash
cedar validate --policies examples/cedar/agent_policy.cedar
```

To integrate with Amazon Verified Permissions or AWS Bedrock AgentCore Gateway, upload `agent_policy.cedar` to your Policy Store and supply the `principal` (`AgentCore::Agent`), `resource` (`AgentCore::McpTool`), and `context` attributes from your MCP gateway authorizer.
