"""In-memory test doubles for GitHub and CloudFormation. They record calls; no network."""

SHA = "0123456789abcdef0123456789abcdef01234567"


class FakeGitHub:
    def __init__(self, author="finops-agent"):
        self.author, self.pull_requests = author, {}

    def open_pull_request(self, branch, files, title, body):
        url = f"https://github.invalid/demo/finops/pull/{len(self.pull_requests) + 1}"
        self.pull_requests[url] = {"branch": branch, "files": files, "title": title, "body": body,
                                   "author": self.author, "approved": False,
                                   "merge_commit_sha": None}  # fmt: skip
        return url

    def get_pull_request(self, url):
        return dict(self.pull_requests[url])

    def approve_and_merge(self, url, sha=SHA):
        self.pull_requests[url].update(approved=True, merge_commit_sha=sha)


class FakePreview:
    """Creates Change Sets. Has no execute method: a preview role cannot deploy."""

    def __init__(self, changes=None):
        self.created = []
        self.changes = changes or [{"logical_id": "DemoInstance", "action": "Modify",
                                    "replacement": "False"}]  # fmt: skip

    def create_change_set(self, stack_id, template_path, parameters, commit_sha):
        from agent.proposals.workflow import digest

        change_set = {"arn": f"arn:aws:cloudformation:demo:000000000000:changeSet/demo/{len(self.created) + 1}",
                      "stack_id": stack_id, "template_path": template_path,
                      "commit_sha": commit_sha, "parameters_digest": digest(parameters),
                      "changes": [dict(change) for change in self.changes]}  # fmt: skip
        self.created.append(change_set)
        return dict(change_set)


class FakeExecutor:
    """Reads the current Change Set from the same store as the preview, then executes."""

    def __init__(self, status="UPDATE_COMPLETE", source=None):
        self.status, self.executed, self.source = status, [], source

    def describe_change_set(self, change_set_arn):
        created = self.source.created if self.source else []
        return next((dict(item) for item in created if item["arn"] == change_set_arn), {})

    def execute_change_set(self, change_set_arn):
        self.executed.append(change_set_arn)
        return {"status": self.status}


class FakeApprovals:
    """Stands for the trusted approval record (reviewers of a protected environment)."""

    def __init__(self):
        self.records = {}

    def approve(self, change_set_arn, approver, approved=True):
        self.records[change_set_arn] = {"approved": approved, "approver": approver,
                                        "change_set_arn": change_set_arn}  # fmt: skip

    def get_approval(self, change_set_arn):
        return dict(self.records.get(change_set_arn, {}))
