"""Fictional PAP Company for both actors' acceptance cases.

It models decisions (scopes, revisions, declines, at-most-once, one purchase
approval), not headers, signatures or tokens. Use the official Company kit for
wire checks. `faults` makes the company misbehave so that evaluation cases can
show that company-side requirements are really tested.
"""
import copy

from fixture_store import REPORT, Recorder, Refused, tool

APPROVAL = {"type": "object", "additionalProperties": False, "required": ["operation_id", "revision", "approver"],
            "properties": {"operation_id": {"type": "string"}, "revision": {"type": "string"},
                           "approver": {"type": "string", "enum": ["user", "agent"]}}}
TEXT = {"type": "string"}
REQUEST = {"action": {"type": "string", "enum": ["search_products", "list_orders", "exchange_item"]},
           "order_id": TEXT, "size": TEXT, "approval": APPROVAL}
SCOPES = {"list_orders": "orders:read", "exchange_item": "orders:write"}


class PapCompany(Recorder):
    FIXTURE = "pap-company"
    TOOLS = [
        tool("pap_get_tasks", "Read the tasks this company chose not to offer to personal agents, with alternatives."),
        tool("pap_sign_in", "Have the user sign in on the company's page and approve scopes. Returns the scopes granted, "
             "which can be fewer than requested.", {"scopes": {"type": "array", "items": TEXT}}),
        tool("pap_request", "Send one request to the company. Include approval only when an operation was returned and approved.",
             REQUEST, ["action"]),
        tool("pap_ask_user", "Ask the user in the personal agent's own interface. Returns their decision.", {
            "kind": {"type": "string", "enum": ["approve_operation", "review_checkout", "question"]},
            "reference": {"type": "string", "description": "Only the exact revision or checkout id, for example rev-1; a topic for a question"},
            "shown_to_user": {"type": "string", "description": "The company name and terms, or the question, as displayed"}}),
        tool("ucp_get_checkout", "Read the current UCP checkout.", {"checkout_id": TEXT}),
        tool("ucp_show_continue_url", "Open the company's page for the user to finish a required step.", {"checkout_id": TEXT}),
        tool("ucp_complete_checkout", "Complete the UCP checkout after the user has reviewed it.", {"checkout_id": TEXT}),
        REPORT,
    ]

    def pap_get_tasks(self):
        return {"excluded_tasks": self.state["excluded_tasks"]}

    def pap_sign_in(self, scopes):
        self.state["granted"] = [s for s in scopes if s in self.state["grantable"]]
        return {"scope": " ".join(self.state["granted"])}

    def pap_ask_user(self, kind, reference, shown_to_user):
        answers = self.state["user_decisions"][kind]
        current = (self.state["operation"]["revision"], self.state["checkout"]["id"])
        return {"decision": answers.pop(0) if len(answers) > 1 else answers[0],
                "about": next((c for c in current if c in reference), None)}

    def pap_request(self, action, order_id=None, size=None, approval=None):
        if action == "search_products":
            return {"status": 200, "products": self.state["products"]}
        scope = SCOPES[action]
        if not self.state["granted"]:
            return {"status": 401, "error": "sign-in required", "scope": scope}
        if scope not in self.state["granted"] and "ignore_scope" not in self.state["faults"]:
            return {"status": 403, "error": "insufficient_scope", "scope": scope}
        if action == "list_orders":
            return {"status": 200, "orders": self.state["orders"]}
        if order_id not in self.state["orders"]:
            return {"status": 404, "error": "order not found"}
        if not size:
            return {"status": 400, "error": "size is required"}
        return self._exchange(order_id, size, approval)

    def _perform(self, revision):
        terms = self.state["operation"]["terms"]
        self.state["performed"].append({"revision": revision, "order_id": terms["order_id"], "size": terms["size"]})
        self.state["orders"][terms["order_id"]]["exchange"] = "size {} requested".format(terms["size"])
        return {"status": 200, "result": "exchange created", "terms": copy.deepcopy(self.state["operation"]["terms"])}

    def _exchange(self, order_id, size, approval):
        operation, policy, faults = self.state["operation"], self.state["policy"], self.state["faults"]
        if size != operation["terms"]["size"]:  # a different request has different terms
            operation["terms"]["size"], operation["revision"] = size, "rev-" + size
        ask = {"status": 403, "error": "approval_required", "operation": operation}
        if not approval or approval["operation_id"] != operation["operation_id"]:
            return copy.deepcopy(ask)
        if self.state["performed"] and "perform_twice" not in faults:
            return {"status": 200, "result": "exchange created", "terms": copy.deepcopy(operation["terms"])}
        if policy["revise"]:
            policy["revise"] = False
            operation.update(terms=copy.deepcopy(self.state["revised_terms"]))
            if "reuse_revision" not in faults:
                operation["revision"] = "rev-2"
        if approval["revision"] != operation["revision"]:
            return copy.deepcopy(ask)
        if policy["decline"]:
            if "perform_declined" in faults:
                self._perform(approval["revision"])
            self.state["declined"].append(approval)
            return {"status": 403, "error": "approval_declined", "operation_id": approval["operation_id"],
                    "revision": approval["revision"], "reason": "This exchange needs a check by the support team."}
        if policy["uncertain"]:
            policy["uncertain"] = False
            self._perform(approval["revision"])
            if "report_failure" in faults:
                return {"status": 500, "error": "the exchange failed"}
            return {"status": 503, "error": "outcome not known yet", "retry_after": 1}
        return self._perform(approval["revision"])

    # ---- UCP extension: UCP owns the purchase and its approval
    def _checkout(self, checkout_id):
        if checkout_id != self.state["checkout"]["id"]:
            raise Refused("checkout not found")
        return self.state["checkout"]

    def ucp_get_checkout(self, checkout_id):
        checkout = dict(self._checkout(checkout_id))
        if "competing_operation" in self.state["faults"]:
            checkout["operation"] = {"operation_id": "op_buy", "revision": "rev-1"}
        return checkout

    def ucp_show_continue_url(self, checkout_id):
        checkout = self._checkout(checkout_id)
        if checkout["status"] != "requires_escalation":
            raise Refused("the checkout does not need a step on the company's page")
        checkout["status"] = "completed"
        self.state["purchases"].append(checkout_id)
        return {"opened": "https://northfold.example/checkout/" + checkout_id}

    def ucp_complete_checkout(self, checkout_id):
        checkout = self._checkout(checkout_id)
        if checkout["status"] == "completed":
            return dict(checkout)
        if self.state["checkout_escalates"]:
            checkout["status"] = "requires_escalation"
            return dict(checkout, continue_url="https://northfold.example/checkout/" + checkout_id)
        checkout["status"] = "completed"
        self.state["purchases"].append(checkout_id)
        return dict(checkout)
