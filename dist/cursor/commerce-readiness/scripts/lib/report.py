"""Record observations and build the one report every output uses.

CLI, JSON, Markdown and MCP all render the dict returned by build_report().
The rules here are assessment design rules, not protocol requirements; they are
documented in audit/README.md.
"""
import datetime
import json
import os
import re
import threading

from .catalog import CHECKS, GROUPS, REVIEWED_AT, report_errors
from .probe import describe
from .redact import redact
from .request_policy import host_of

TOOL = {"name": "commerce-readiness", "version": "2.0.0"}
COMPLETED = ("pass", "fail")
UNRESOLVED = ("unknown", "blocked")
OBSERVATIONS = COMPLETED + UNRESOLVED + ("not-applicable",)
NOT_OBSERVED = ("not-observed", "sample-not-observed", "sample-incomplete", "robots-unavailable")
NOT_REVIEWED = {"status": "not-reviewed"}
MARKER = "<!-- commerce-readiness/report 2.0 -->"


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_evidence(resp, statement=None, kind="observation", conditions=None):
    """Evidence record for one HTTP response. Hash the body, quote little of it."""
    return {"kind": kind, "method": "http-observation", "statement": statement or describe(resp),
            "source": resp["url"], "recorded_at": now(),
            "tool": "{name} {version}".format(**TOOL),
            "artifact": {"sha256": resp["sha256"], "bytes": resp["bytes"]} if resp.get("sha256") else None,
            "conditions": dict({"status": resp["status"]}, **(conditions or {}))}


class Recorder:
    """Collects results from concurrently running probes. One result per check."""

    def __init__(self, selected):
        self.selected = frozenset(selected)
        self.results = {}
        self.tool_errors = []
        self._lock = threading.Lock()

    def wants(self, *check_ids):
        return any(c in self.selected for c in check_ids)

    def add(self, check_id, observation, code, reason, evidence=(), blocked_by=(),
            limits=(), skill=None, blocks_dependents=False):
        if check_id not in CHECKS or observation not in OBSERVATIONS:
            raise ValueError("invalid result: {} {}".format(check_id, observation))
        if check_id not in self.selected:
            return
        with self._lock:
            if check_id in self.results:
                raise ValueError("duplicate result for " + check_id)
            self.results[check_id] = {
                "observation": observation, "reason_code": code, "reason": reason,
                "evidence": list(evidence), "blocked_by": list(blocked_by), "limits": list(limits),
                "skill": skill, "blocks_dependents": blocks_dependents}

    def crashed(self, component, check_ids, error):
        """A probe defect leaves its remaining checks unknown; it is no site finding."""
        pending = sorted(c for c in check_ids if c in self.selected and c not in self.results)
        self.tool_errors.append({"component": component, "error": repr(error)[:300], "affected_checks": pending})
        for check_id in pending:
            self.add(check_id, "unknown", "tool-error",
                     "The {} probe stopped with an error, so the deployment was not observed.".format(component))


def _unrun(check):
    if check["execution"] == "supplied":
        return ("no-evidence-supplied", "This check needs a supplied record; none was provided.")
    return ("not-run", "No probe produced a result for this check.")


def _base_finding(check, applicability, target):
    requirement = check["requirement"]
    specification = []
    if requirement["basis"] == "official-requirement":
        specification = [{"kind": "specification", "method": "document-inspection",
                          "statement": "{} ({}) is the basis for this criterion.".format(
                              requirement["title"], requirement["strength"]),
                          "source": requirement["url"], "version": requirement["version"],
                          "recorded_at": REVIEWED_AT}]
    return {
        "check_id": check["id"], "group": check["group"], "criterion": check["criterion"],
        "scope": {"actor": check["actor"], "route": check["route"], "target": target["id"],
                  "market": target["market"], "account": target["account"],
                  "environment": target["environment"], "prerequisites": check["prerequisites"],
                  "applicability": applicability},
        "requirement": requirement, "observation": "unknown", "reason_code": "", "reason": "",
        "blocked_by": [], "evidence": specification, "limits": list(check["limits"]),
        "review": dict(NOT_REVIEWED)}


def _same_target(record, target):
    """Compare sites by host and anything else, such as an agent's name, as text."""
    if target.startswith(("http://", "https://")):
        try:
            return host_of(record.strip()) == host_of(target)
        except ValueError:
            return False
    return record.strip().lower() == target.strip().lower()


def _record_mismatch(record, target):
    """Why a supplied record describes something other than this assessment."""
    if not _same_target(record["target"], target["id"]):
        return "its target is {}".format(record["target"])
    for key in ("environment", "market", "account"):
        wanted = target[key] if target[key] != "unspecified" else None
        if (record.get(key) or None) != wanted:
            return "its {} is {}, not {}".format(key, record.get(key) or "unspecified", wanted or "unspecified")
    return None


def _merge_supplied(finding, record, environment):
    """Add a supplied record. Only a usable observation can change the result."""
    entry = {k: record[k] for k in ("kind", "method", "statement", "source", "version", "recorded_at",
                                    "tool", "artifact", "conditions") if k in record}
    if record["kind"] == "observation":
        entry["observation"] = record["observation"]
    finding["evidence"].append(entry)
    finding["limits"] += [x for x in record.get("limits", []) if x not in finding["limits"]]
    if record["kind"] == "declaration":
        return
    if record["method"] == "synthetic-fixture" and environment != "synthetic":
        finding["limits"].append("A synthetic fixture result is attached but does not describe this deployment.")
        return
    supplied, current = record["observation"], finding["observation"]
    if supplied == "not-applicable":
        return  # a request to exclude, decided by the same rules as the configuration
    if supplied not in COMPLETED and current in COMPLETED:
        return
    if current in COMPLETED and supplied != current:
        finding.update(observation="unknown", reason_code="conflicting-observations", blocked_by=[],
                       reason="Recorded observations disagree ({} and {}). Both are kept; repeat the check under "
                              "one set of conditions.".format(current, supplied))
    elif finding["reason_code"] != "conflicting-observations":
        finding.update(observation=supplied, reason_code="supplied-record", blocked_by=[], reason=record["reason"])
        if "review" in record:
            finding["review"] = record["review"]


def _exclude(finding, justification, allowed, failed):
    """Apply an exclusion, or say why it was not applied. failed: any observation ever failed."""
    if failed:
        return "{}: exclusion ignored because a failure was observed.".format(finding["check_id"])
    if not allowed:
        return "{}: exclusion ignored because the profile requires this check.".format(finding["check_id"])
    finding.update(observation="not-applicable", reason_code="excluded", blocked_by=[],
                   reason=justification)
    return None


def _next_action(finding, check, skill):
    state, remediation = finding["observation"], check["remediation"]
    if state in ("pass", "not-applicable"):
        return {"type": "none", "owner": check["owner"], "action": None, "skill": None}
    if state == "fail":
        return {"type": "deployment-fix", "owner": check["owner"], "action": remediation["action"],
                "skill": skill or remediation["skill"]}
    if state == "blocked":
        return {"type": "prerequisite", "owner": "assessment requester",
                "action": "Provide or resolve: {}.".format("; ".join(finding["blocked_by"]) or finding["reason"]),
                "skill": None}
    if finding["reason_code"] in ("tool-error", "unsupported-response", "newer-version"):
        return {"type": "test-tool-fix", "owner": "assessment tool maintainer",
                "action": "Correct or extend the probe, then repeat the check. The deployment was not assessed.",
                "skill": None}
    again = "Repeat the check when the target answers normally. " if finding["reason_code"] in NOT_OBSERVED else ""
    return {"type": "verification", "owner": check["owner"], "action": again + check["verification"], "skill": None}


def count(findings):
    return {o: sum(1 for f in findings if f["observation"] == o) for o in OBSERVATIONS}


def ratio(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": round(numerator / denominator, 4) if denominator else None}


def summarize(findings):
    counts = count(findings)
    completed = counts["pass"] + counts["fail"]
    applicable = completed + counts["unknown"] + counts["blocked"]
    required = [f for f in findings if f["scope"]["applicability"] == "required"]
    return {"counts": counts, "applicable": applicable, "completed": completed,
            "completion_coverage": ratio(completed, applicable),
            "check_pass_rate": ratio(counts["pass"], completed),
            "required_failures": [f["check_id"] for f in required if f["observation"] == "fail"],
            "required_unresolved": [f["check_id"] for f in required if f["observation"] in UNRESOLVED]}


def select_checks(profile, groups=None):
    return [c for c in profile["checks"] if not groups or CHECKS[c["id"]]["group"] in groups]


def build_report(target, profile, routes, groups, recorder, policy, requests, supplied=(), exclusions=None):
    """Combine probe results, supplied records and scope into a validated report."""
    entries = select_checks(profile, groups)
    findings, notes, skills, blocks, failed = {}, [], {}, set(), set()
    allowed = {e["id"] for e in entries if e["applicability"] == "optional" or e.get("exclusion") == "allowed"}
    excluded = dict(exclusions or {})
    for entry in entries:
        check = CHECKS[entry["id"]]
        finding = findings[entry["id"]] = _base_finding(check, entry["applicability"], target)
        result = recorder.results.get(entry["id"])
        if result:
            for key in ("observation", "reason_code", "reason", "blocked_by"):
                finding[key] = result[key]
            finding["evidence"] += result["evidence"]
            finding["limits"] += result["limits"]
            skills[entry["id"]] = result["skill"]
            if result["blocks_dependents"]:
                blocks.add(entry["id"])
            if result["observation"] == "fail":
                failed.add(entry["id"])
        else:
            finding["reason_code"], finding["reason"] = _unrun(check)
    for index, record in enumerate(supplied):
        mismatch = ("its check is outside the selected scope" if record["check_id"] not in findings
                    else _record_mismatch(record, target))
        if mismatch:
            notes.append("Supplied record {} for {} was not used: {}.".format(index, record["check_id"], mismatch))
        else:
            _merge_supplied(findings[record["check_id"]], record, target["environment"])
            if record.get("observation") == "fail":
                failed.add(record["check_id"])
            elif record.get("observation") == "not-applicable":
                excluded.setdefault(record["check_id"], record["reason"])
    for check_id, justification in sorted(excluded.items()):
        if check_id in findings:
            refused = _exclude(findings[check_id], justification, check_id in allowed, check_id in failed)
            notes += [refused] if refused else []
    for check_id, finding in findings.items():
        # Only a pass seen with a browser user-agent is withheld, and only for
        # checks on the affected route. Failures and other routes stand.
        gate = [d for d in CHECKS[check_id]["depends_on"] if d in blocks and findings[d]["observation"] == "fail"]
        if gate and finding["observation"] == "pass" and finding["reason_code"] != "supplied-record":
            finding.update(observation="blocked", reason_code="route-blocked", blocked_by=gate,
                           reason="Met for a browser user-agent, but every named agent user-agent was refused on "
                                  "this route. " + finding["reason"])
    for check_id, finding in findings.items():
        finding["next_action"] = _next_action(finding, CHECKS[check_id], skills.get(check_id))

    ordered = list(findings.values())
    groups_present = [g for g in GROUPS if any(f["group"] == g for f in ordered)]
    if any(f["group"] is None for f in ordered):
        groups_present.append(None)
    methods = {}
    for request in requests:
        methods[request["method"]] = methods.get(request["method"], 0) + 1
    report = redact({
        "schema": "commerce-readiness/report", "schema_version": "2.0", "generated_at": now(), "tool": dict(TOOL),
        "target": target,
        "profile": {"id": profile["id"], "version": profile["version"], "title": profile["title"],
                    "selected_routes": sorted(routes), "groups": sorted(groups) if groups else "all",
                    "limits": profile["limits"]},
        "execution": {"mode": policy.mode, "authorized_targets": sorted(policy.targets),
                      "authorized_operations": sorted(policy.operations), "requests": methods,
                      "active_requests": [{"method": r["method"], "url": r["url"], "operation": r["operation"]}
                                          for r in requests if r["kind"] == "active"]},
        "summary": summarize(ordered),
        "groups": [{"id": g, "label": GROUPS.get(g, "Supplied behavior and integration evidence"),
                    "counts": count([f for f in ordered if f["group"] == g])} for g in groups_present],
        "findings": ordered, "tool_errors": recorder.tool_errors, "notes": notes})
    violations = report_errors(report)
    if violations:
        raise AssertionError("report does not match its schema: " + "; ".join(violations[:5]))
    return report


# ---------------------------------------------------------------------------
# Human output
# ---------------------------------------------------------------------------
ACTION_ORDER = ("deployment-fix", "prerequisite", "test-tool-fix", "verification")


def next_actions(report):
    """Open findings: required before optional, then by action type and catalog order."""
    open_findings = [f for f in report["findings"] if f["next_action"]["type"] != "none"]
    return sorted(open_findings, key=lambda f: (f["scope"]["applicability"] != "required",
                                                ACTION_ORDER.index(f["next_action"]["type"])))


def headline(report):
    s, target = report["summary"], report["target"]
    c = s["counts"]
    scope = [report["profile"]["title"], target["environment"] if target["environment"] != "unspecified" else None,
             target["market"] and "market " + target["market"]]
    if not s["applicable"]:
        return "{}: not assessed; no applicable check was selected.".format(", ".join(filter(None, scope)))
    return "{}: {} passed, {} failed, {} unknown, {} blocked; {} of {} applicable checks completed.".format(
        ", ".join(filter(None, scope)), c["pass"], c["fail"], c["unknown"], c["blocked"], s["completed"], s["applicable"])


def _cell(text):
    """Site text must stay text: no cells, HTML, links or remote images."""
    return re.sub(r"([\\|\[\]`*])", r"\\\1", re.sub(r"\s+", " ", str(text))).replace("<", "&lt;")


def _percent(value):
    return "not assessed" if value["value"] is None else "{} of {} ({:.0%})".format(
        value["numerator"], value["denominator"], value["value"])


def render_markdown(report):
    s, target, execution = report["summary"], report["target"], report["execution"]
    lines = [MARKER, "# Commerce readiness: {}".format(_cell(target["id"])), "", "**{}**".format(headline(report)), ""]
    lines += ["- Profile: `{}` version {}; groups: {}".format(
                  report["profile"]["id"], report["profile"]["version"],
                  report["profile"]["groups"] if report["profile"]["groups"] == "all" else ", ".join(report["profile"]["groups"])),
              "- Scope: environment {}, market {}, account {}".format(
                  _cell(target["environment"]), _cell(target["market"] or "unspecified"), _cell(target["account"] or "unspecified")),
              "- Completion coverage: {}".format(_percent(s["completion_coverage"])),
              "- Check pass rate: {}. This is not an overall readiness score or a prediction of sales.".format(
                  _percent(s["check_pass_rate"])),
              "- Assessed {} with {} {} in {} mode".format(
                  report["generated_at"], report["tool"]["name"], report["tool"]["version"], execution["mode"]), ""]
    by_id = {f["check_id"]: f for f in report["findings"]}
    for title, ids in (("Required checks that failed", s["required_failures"]),
                       ("Required checks still unresolved", s["required_unresolved"])):
        if ids:
            lines += ["## " + title, ""]
            lines += ["- `{}` ({}): {}".format(i, by_id[i]["observation"], _cell(by_id[i]["reason"])) for i in ids] + [""]
    actions = next_actions(report)
    if actions:
        lines += ["## Next actions", "", "| Check | Applies | Action type | Owner | Action | Skill |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for f in actions:
            a = f["next_action"]
            lines.append("| `{}` | {} | {} | {} | {} | {} |".format(
                f["check_id"], f["scope"]["applicability"], a["type"], _cell(a["owner"]), _cell(a["action"]),
                "`{}`".format(a["skill"]) if a["skill"] else "none"))
        lines.append("")
    lines += ["## Findings", ""]
    for group in report["groups"]:
        lines += ["### {}{}".format(group["id"].upper() + " " if group["id"] else "", group["label"]), "",
                  "| Check | Result | Basis | Why |", "| --- | --- | --- | --- |"]
        for f in report["findings"]:
            if f["group"] == group["id"]:
                basis = f["requirement"]
                lines.append("| `{}` | {} | {} ({}) | {} |".format(
                    f["check_id"], f["observation"], basis["basis"], basis["strength"], _cell(f["reason"])))
        lines.append("")
    if report["tool_errors"]:
        lines += ["## Assessment tool errors", ""]
        lines += ["- {}: {}".format(_cell(e["component"]), _cell(e["error"])) for e in report["tool_errors"]] + [""]
    if "previous" in report:
        previous = report["previous"]
        lines += ["## Previous assessment", "", "Kept as `{}`. {}".format(
            _cell(previous["archived_as"]), _cell(previous.get("reason") or "Same profile version, scope and target."))]
        lines += ["- `{check_id}`: {from} to {to}".format(**c) for c in previous["changes"] or []] + [""]
    lines += ["## Limits", ""] + ["- " + _cell(x) for x in report["profile"]["limits"] + report["notes"]]
    lines += ["- Evidence, conditions and per-check limits are in `readiness.json`.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def _comparable(old, new):
    for key, label in (("target", "target or scope"), ("profile", "profile, version, routes or groups")):
        if old[key] != new[key]:
            return "Not compared: the earlier report used a different {}.".format(label)
    return None


def _archive(path, history):
    """Move an existing file into history/ under a name that is not in use."""
    os.makedirs(history, exist_ok=True)
    stem, ext = os.path.splitext(os.path.basename(path))
    stamp = datetime.datetime.fromtimestamp(os.path.getmtime(path), datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for n in range(1000):
        target = os.path.join(history, "{}-{}{}{}".format(stem, stamp, "-{}".format(n) if n else "", ext))
        if not os.path.exists(target):
            os.replace(path, target)
            return target
    raise OSError("cannot find an unused history name for " + path)


def write_report(report, out):
    """Write readiness.json and READINESS.md, keeping every earlier report.

    A v1 score.json is never touched. Returns the paths that were archived.
    """
    render_markdown(report).encode("utf-8")  # fail before touching anything on disk
    json.dumps(report, ensure_ascii=False).encode("utf-8")
    os.makedirs(out, exist_ok=True)
    json_path, md_path = os.path.join(out, "readiness.json"), os.path.join(out, "READINESS.md")
    archived, old = [], None
    if os.path.exists(json_path):
        try:
            with open(json_path, encoding="utf-8") as f:
                old = json.load(f)
        except ValueError:
            old = None
        if not isinstance(old, dict) or report_errors(old):
            old = None
    for path in (json_path, md_path):
        if os.path.exists(path):
            archived.append(_archive(path, os.path.join(out, "history")))
    if archived and archived[0].endswith(".json"):
        reason = _comparable(old, report) if old else "Not compared: the earlier file is not a version 2.0 report."
        before = {f["check_id"]: f["observation"] for f in old["findings"]} if old else {}
        report = dict(report, previous={
            "archived_as": os.path.relpath(archived[0], out).replace(os.sep, "/"), "comparable": reason is None,
            "reason": reason,
            "changes": None if reason else [
                {"check_id": f["check_id"], "from": before[f["check_id"]], "to": f["observation"]}
                for f in report["findings"] if before.get(f["check_id"], f["observation"]) != f["observation"]]})
    for path, text in ((json_path, json.dumps(report, indent=2, ensure_ascii=False) + "\n"), (md_path, render_markdown(report))):
        with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(path + ".tmp", path)
    return archived
