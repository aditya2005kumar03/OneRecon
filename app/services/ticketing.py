"""Jira / ServiceNow integration for unresolved breaks.

Configured through environment variables; when neither system is configured
OneRecon creates a local ticket (``ONR-<n>``) so the workflow is still traceable.
"""
from __future__ import annotations

import logging

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


def available_systems() -> list[str]:
    s = get_settings()
    out = ["local"]
    if s.jira_url and s.jira_token and s.jira_project:
        out.insert(0, "jira")
    if s.servicenow_instance and s.servicenow_user:
        out.insert(0, "servicenow")
    return out


def create_ticket(system: str, summary: str, description: str, priority: str, local_seq: int) -> dict:
    s = get_settings()
    system = system or available_systems()[0]
    if system == "jira":
        if not (s.jira_url and s.jira_token and s.jira_project):
            raise ValueError("Jira is not configured (ONERECON_JIRA_URL / _USER / _TOKEN / _PROJECT)")
        pr = {"critical": "Highest", "high": "High", "medium": "Medium"}.get(priority, "Low")
        r = httpx.post(f"{s.jira_url.rstrip('/')}/rest/api/2/issue", timeout=20, auth=(s.jira_user, s.jira_token),
                       json={"fields": {"project": {"key": s.jira_project}, "summary": summary[:250],
                                        "description": description, "issuetype": {"name": "Task"},
                                        "priority": {"name": pr}}})
        r.raise_for_status()
        key = r.json()["key"]
        return {"system": "jira", "ref": key, "url": f"{s.jira_url.rstrip('/')}/browse/{key}"}
    if system == "servicenow":
        if not (s.servicenow_instance and s.servicenow_user):
            raise ValueError("ServiceNow is not configured")
        urg = {"critical": "1", "high": "1", "medium": "2"}.get(priority, "3")
        base = f"https://{s.servicenow_instance}.service-now.com"
        r = httpx.post(f"{base}/api/now/table/incident", timeout=20, auth=(s.servicenow_user, s.servicenow_password),
                       json={"short_description": summary[:160], "description": description, "urgency": urg})
        r.raise_for_status()
        res = r.json()["result"]
        return {"system": "servicenow", "ref": res["number"],
                "url": f"{base}/nav_to.do?uri=incident.do?sys_id={res['sys_id']}"}
    return {"system": "local", "ref": f"ONR-{local_seq}", "url": ""}
