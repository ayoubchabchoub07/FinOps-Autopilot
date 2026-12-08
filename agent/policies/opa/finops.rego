# B15 policies over structured objects. Fail closed: `allow` is true only with no denial.
# The same reason codes are implemented in agent/proposals/gate.py; scripts/policy.py checks
# both against agent/policies/cases.json so the two cannot drift silently.
package finops

import rego.v1

# ---------------------------------------------------------------- proposal (PR may be opened)
default proposal.allow := false

proposal.allow if count(proposal.deny) == 0

proposal.deny contains "prod_environment" if input.resource.environment == "prod"

proposal.deny contains "unknown_environment" if not input.resource.environment in {"dev", "test", "prod"}

proposal.deny contains "data_risk" if input.finding.data_risk == true

proposal.deny contains "metrics_insufficient" if input.finding.metrics_missing == true

proposal.deny contains "metrics_insufficient" if not input.resource.observation_days >= 14

proposal.deny contains "unmanaged_stack" if not input.resource.cloudformation_stack_id in input.policy.approved_stacks

proposal.deny contains "risk_too_high" if not input.risk.score < input.policy.max_risk_score

proposal.deny contains "change_not_allowlisted" if not input.change.parameter in input.policy.allowed_parameters

proposal.deny contains "below_minimum_size" if not input.change.to in input.policy.allowed_instance_types

proposal.deny contains "unauthorized_requester" if not input.authorization.requested_by in input.policy.proposers

# The agent may only shrink: the target must come strictly before the source in size_order.
# Any missing field leaves is_downsize undefined, which denies.
proposal.deny contains "not_a_downsize" if not is_downsize

is_downsize if {
	some i, source in input.policy.size_order
	source == input.change.from
	some j, target in input.policy.size_order
	target == input.change.to
	j < i
}

# ---------------------------------------------------------------- execution (Change Set may run)
default execution.allow := false

execution.allow if count(execution.deny) == 0

execution.deny contains "policy_denied" if not input.proposal_policy_result == "allow"

execution.deny contains "pr_not_approved" if not input.pull_request.approved == true

execution.deny contains "commit_mismatch" if not input.change_set.commit_sha == input.pull_request.merge_commit_sha

execution.deny contains "commit_mismatch" if not regex.match(`^[0-9a-f]{40}$`, input.change_set.commit_sha)

execution.deny contains "stack_mismatch" if not input.change_set.stack_id == input.proposal.stack_id

execution.deny contains "parameters_changed" if not input.change_set.parameters_digest == input.proposal.parameters_digest

execution.deny contains "unexpected_remove_or_replace" if {
	some change in input.change_set.changes
	not change.action == "Modify"
}

execution.deny contains "unexpected_remove_or_replace" if {
	some change in input.change_set.changes
	not change.replacement == "False"
}

execution.deny contains "unexpected_remove_or_replace" if count(input.change_set.changes) == 0

execution.deny contains "unexpected_remove_or_replace" if not is_array(input.change_set.changes)

execution.deny contains "unexpected_remove_or_replace" if {
	some change in input.change_set.changes
	not change.logical_id in input.proposal.expected_logical_ids
}

execution.deny contains "changeset_not_approved" if not input.approval.change_set_arn == input.change_set.arn

execution.deny contains "changeset_not_approved" if not input.approval.approved == true

execution.deny contains "approver_not_authorized" if not input.approval.approver in input.policy.approvers

execution.deny contains "approver_is_author" if input.approval.approver == input.pull_request.author

# ---------------------------------------------------------------- fail closed on missing fields
# A reference that does not exist makes a comparison undefined rather than false, so every
# field the rules above rely on is also required explicitly here.
proposal.deny contains "unknown_environment" if not input.resource.environment

proposal.deny contains "metrics_insufficient" if not input.resource.observation_days

proposal.deny contains "unmanaged_stack" if not input.resource.cloudformation_stack_id

proposal.deny contains "unmanaged_stack" if not input.policy.approved_stacks

proposal.deny contains "risk_too_high" if not input.risk.score

proposal.deny contains "risk_too_high" if not input.policy.max_risk_score

proposal.deny contains "change_not_allowlisted" if not input.change.parameter

proposal.deny contains "change_not_allowlisted" if not input.policy.allowed_parameters

proposal.deny contains "below_minimum_size" if not input.change.to

proposal.deny contains "below_minimum_size" if not input.policy.allowed_instance_types

proposal.deny contains "unauthorized_requester" if not input.authorization.requested_by

proposal.deny contains "unauthorized_requester" if not input.policy.proposers

execution.deny contains "policy_denied" if not input.proposal_policy_result

execution.deny contains "pr_not_approved" if not input.pull_request.approved

execution.deny contains "commit_mismatch" if not input.change_set.commit_sha

execution.deny contains "commit_mismatch" if not input.pull_request.merge_commit_sha

execution.deny contains "stack_mismatch" if not input.change_set.stack_id

execution.deny contains "stack_mismatch" if not input.proposal.stack_id

execution.deny contains "parameters_changed" if not input.change_set.parameters_digest

execution.deny contains "parameters_changed" if not input.proposal.parameters_digest

execution.deny contains "unexpected_remove_or_replace" if not input.change_set.changes

execution.deny contains "unexpected_remove_or_replace" if not input.proposal.expected_logical_ids

execution.deny contains "unexpected_remove_or_replace" if {
	some change in input.change_set.changes
	not change.action
}

execution.deny contains "unexpected_remove_or_replace" if {
	some change in input.change_set.changes
	not change.replacement
}

execution.deny contains "unexpected_remove_or_replace" if {
	some change in input.change_set.changes
	not change.logical_id
}

execution.deny contains "changeset_not_approved" if not input.approval.change_set_arn

execution.deny contains "changeset_not_approved" if not input.change_set.arn

execution.deny contains "changeset_not_approved" if not input.approval.approved

execution.deny contains "approver_not_authorized" if not input.approval.approver

execution.deny contains "approver_not_authorized" if not input.policy.approvers