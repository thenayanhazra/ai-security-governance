// Reference Policy Enforcement Layer (Cedar — AWS Bedrock AgentCore / Amazon Verified Permissions)
// Enforces AI security governance controls outside the model:
//   IAM-01  Distinct non-human identity for every agent
//   IAM-02  Least privilege, read-only default scope, no token passthrough
//   SUP-01  Approved MCP tool namespaces only
//   SUP-02  Verified MCP tool-definition SHA-256 fingerprint (rug-pull protection)
//   ACT-01  Parameter-bound human approval for destructive or consequential tools
//   ACT-02  Tool allow-list and scope enforced outside the model
//   HUM-02  Meaningful human oversight (reject ceremonial <3s rubber-stamp approvals)

// 1. Default read-only scope (IAM-02, ACT-02):
// Permit registered non-human agents to call read-only tools inside their approved
// MCP namespaces when the tool definition matches its approved fingerprint.
@id("permit-readonly-default-scope")
permit (
    principal is AgentCore::Agent,
    action == AgentCore::Action::"invokeTool",
    resource is AgentCore::McpTool
)
when {
    principal.identityType == "non_human" &&
    resource.accessMode == "read_only" &&
    resource.destructive == false &&
    resource.namespace in principal.approvedNamespaces &&
    resource.definitionSha256 == resource.approvedSha256
};

// 2. Write / mutating tool invocation with explicit approval (ACT-01, ACT-02):
// Permit Tier 2 agents to invoke non-destructive write tools only with explicit,
// parameter-bound human approval. Tier 3 agents may invoke allow-listed non-destructive
// write tools within their approved namespace.
@id("permit-write-tool-tiered")
permit (
    principal is AgentCore::Agent,
    action == AgentCore::Action::"invokeTool",
    resource is AgentCore::McpTool
)
when {
    principal.identityType == "non_human" &&
    resource.accessMode == "write" &&
    resource.destructive == false &&
    resource.namespace in principal.approvedNamespaces &&
    resource.definitionSha256 == resource.approvedSha256 &&
    (
        (principal.autonomyTier == 3 && resource.id in principal.autonomousAllowlist) ||
        (
            principal.autonomyTier >= 2 &&
            context.humanApprovalGranted == true &&
            context.approvalParamsSha256 == context.toolParamsSha256
        )
    )
};

// 3. Destructive tool invocation requires explicit human approval (ACT-01, HUM-02):
// Permit Tier 2+ agents to invoke destructive tools only when a human approver
// approved the exact parameter digest after meaningful review (>= 3 seconds, KRI-07).
@id("permit-destructive-with-human-approval")
permit (
    principal is AgentCore::Agent,
    action == AgentCore::Action::"invokeTool",
    resource is AgentCore::McpTool
)
when {
    principal.identityType == "non_human" &&
    principal.autonomyTier >= 2 &&
    resource.destructive == true &&
    resource.namespace in principal.approvedNamespaces &&
    resource.definitionSha256 == resource.approvedSha256 &&
    context.humanApprovalGranted == true &&
    context.approvalParamsSha256 == context.toolParamsSha256 &&
    context.approvalDurationSeconds >= 3
};

// 4. Hard forbid: destructive tools without parameter-bound human approval (ACT-01, HUM-02)
@id("forbid-destructive-without-approval")
forbid (
    principal is AgentCore::Agent,
    action == AgentCore::Action::"invokeTool",
    resource is AgentCore::McpTool
)
when {
    resource.destructive == true
}
unless {
    context.humanApprovalGranted == true &&
    context.approvalParamsSha256 == context.toolParamsSha256 &&
    context.approvalDurationSeconds >= 3
};

// 5. Hard forbid: block unapproved MCP tool namespaces and tool rug pulls (SUP-01, SUP-02)
@id("forbid-unapproved-mcp-namespace")
forbid (
    principal is AgentCore::Agent,
    action == AgentCore::Action::"invokeTool",
    resource is AgentCore::McpTool
)
unless {
    resource.namespace in context.approvedMcpNamespaces &&
    resource.definitionSha256 == resource.approvedSha256
};

// 6. Hard forbid: block human/shared credentials and upstream token passthrough (IAM-01, IAM-02)
@id("forbid-shared-identity-or-passthrough")
forbid (
    principal is AgentCore::Agent,
    action == AgentCore::Action::"invokeTool",
    resource is AgentCore::McpTool
)
when {
    principal.identityType != "non_human" ||
    context.tokenPassthrough == true
};
