"""Sunny Bay's fleet data and the service-order write-back.

Sample-data mode (`AGENT_DRY_RUN=1`, the default in app.yaml) runs entirely on the canned
Sunny Bay data below, so the agent works with no Genie spaces, no catalog and no SQL warehouse.
The values match the workshop's `coffee_maintenance` tables (Lab 0), so the story is consistent.

The live `create_service_order` path calls the Unity Catalog function that Lab 0 creates. It is
not exercised in the Lab 3 flow; Lab 4 governs that write-back.
"""
from __future__ import annotations

import os
from typing import Any

# machine, location, manager, unresolved_faults, fault_code, weekly_revenue
FLEET = [
    ("CBM-003", "Mission",         "Sara Nguyen",   3, "E-07", 8200),
    ("CBM-009", "North Beach",     "Diego Alvarez", 2, "E-07", 6100),
    ("CBM-001", "Hayes Valley",    "Priya Shah",    1, "E-14", 9400),
    ("CBM-007", "Richmond",        "Tom Becker",    1, "E-02", 4300),
    ("CBM-011", "Pacific Heights", "Lena Novak",    0, None,   7200),
]

LOCATIONS = [row[1] for row in FLEET]

MANAGERS = {row[1]: {"name": row[2], "email": f"{row[2].split()[0].lower()}@sunnybay.example"}
            for row in FLEET}

# Fault code -> recommended part (feeds the service order's technician notes).
PARTS = {"E-07": "SIE-EQ9-PUMP-003", "E-14": "SIE-EQ9-VALVE-014", "E-02": "DEL-MAE-SEAL-002"}


def dry_run() -> bool:
    return os.environ.get("AGENT_DRY_RUN", "0") == "1"


def recommended_part(fault_code: str | None) -> str:
    return PARTS.get(fault_code or "", "TBD")


def load_fleet() -> list[dict[str, Any]]:
    """Each machine with its unresolved faults, fault code, weekly revenue and manager.

    Sample-data mode reads the canonical table above. (Live Genie parsing is part of Lab 4.)
    """
    rows = []
    for machine, location, _manager, unresolved, code, revenue in FLEET:
        rows.append({
            "machine_id": machine,
            "location": location,
            "manager": MANAGERS[location],
            "unresolved_faults": unresolved,
            "fault_code": code,
            "weekly_revenue": revenue,
            "revenue_at_risk": revenue,  # a down machine puts its store's weekly revenue at risk
        })
    return rows


def answer_question(question: str) -> str:
    """Sample answers for the two Genie questions the agent can route to."""
    q = question.lower()
    if "revenue" in q or "sales" in q:
        rows = [f"{row[1]}: ${row[5]:,}/wk" for row in FLEET]
        return "Weekly revenue by store — " + "; ".join(rows)
    rows = [f"{row[0]} ({row[1]}): {row[3]} unresolved fault(s)"
            + (f", code {row[4]}" if row[4] else "") for row in FLEET if row[3] > 0]
    return "Machines with unresolved faults — " + "; ".join(rows)


def create_service_order(machine_id: str, fault_code: str, part_id: str,
                         technician_notes: str) -> dict[str, Any]:
    """The accountable action. The graph only calls this after Marc approves at the gate."""
    if dry_run():
        return {"order_id": f"SO-DRYRUN-{machine_id}", "status": "created",
                "machine_id": machine_id, "part_id": part_id}
    # Live path (not part of the Lab 3 flow): call the Lab 0 UC function through a SQL warehouse.
    from databricks.sdk import WorkspaceClient

    catalog = os.environ.get("CATALOG", "sunny_bay_roastery")
    w = WorkspaceClient()
    warehouse_id = os.environ["WAREHOUSE_ID"]
    stmt = w.statement_execution.execute_statement(
        warehouse_id=warehouse_id,
        statement=(f"SELECT `{catalog}`.coffee_maintenance.create_service_order("
                   f":m, :f, :p, :n) AS order_id"),
        parameters=[{"name": "m", "value": machine_id},
                    {"name": "f", "value": fault_code},
                    {"name": "p", "value": part_id},
                    {"name": "n", "value": technician_notes}],
    )
    order_id = stmt.result.data_array[0][0] if stmt.result and stmt.result.data_array else None
    return {"order_id": order_id, "status": "created", "machine_id": machine_id,
            "part_id": part_id}
