import sys
from pathlib import Path

import pandas as pd
import streamlit as st


PROJECT_ROOT = Path(__file__).resolve().parents[2]
UI_DIRECTORY = PROJECT_ROOT / "ui"
TICKETS_FILE = PROJECT_ROOT / "data" / "tickets_all.csv"
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(UI_DIRECTORY))

from components.metrics import display_mttr_report


st.set_page_config(page_title="MTTR Report", page_icon="📊", layout="wide")
st.title("MTTR Performance Dashboard")
st.write("Review historical resolution times from the project ticket dataset.")
st.divider()


def build_mttr_report(csv_path):
    if not csv_path.exists():
        raise FileNotFoundError(f"Ticket dataset not found: {csv_path}")

    tickets = pd.read_csv(csv_path)
    required = {"priority", "status", "created_at", "resolved_at"}
    missing = required - set(tickets.columns)
    if missing:
        raise ValueError(f"Ticket dataset is missing columns: {', '.join(sorted(missing))}")

    resolved = tickets.loc[
        tickets["status"].astype(str).str.casefold().eq("resolved")
        & tickets["resolved_at"].notna()
        & tickets["resolved_at"].astype(str).str.strip().ne("")
    ].copy()

    resolved["created_at"] = pd.to_datetime(resolved["created_at"], errors="coerce")
    resolved["resolved_at"] = pd.to_datetime(resolved["resolved_at"], errors="coerce")
    resolved["resolution_hours"] = (
        resolved["resolved_at"] - resolved["created_at"]
    ).dt.total_seconds() / 3600
    resolved = resolved.loc[
        resolved["resolution_hours"].notna()
        & resolved["resolution_hours"].ge(0)
    ]

    if resolved.empty:
        return {"historical_mttr": None, "assisted_mttr": None, "by_priority": {}}

    by_priority = resolved.groupby("priority", dropna=False).agg(
        historical_mttr=("resolution_hours", "mean"),
        ticket_count=("resolution_hours", "size"),
    ).sort_index()
    priority_report = {
        str(priority): {
            "historical_mttr": float(row["historical_mttr"]),
            "ticket_count": int(row["ticket_count"]),
        }
        for priority, row in by_priority.iterrows()
    }

    return {
        "historical_mttr": float(resolved["resolution_hours"].mean()),
        "assisted_mttr": None,
        "resolved_ticket_count": int(len(resolved)),
        "by_priority": priority_report,
    }


try:
    report = build_mttr_report(TICKETS_FILE)
    if report.get("resolved_ticket_count", 0):
        st.caption(f"Based on {report['resolved_ticket_count']:,} resolved tickets.")
        display_mttr_report(report)
    else:
        st.info("No resolved ticket timing data is available in the dataset.")
except (OSError, ValueError, pd.errors.ParserError) as error:
    st.error(f"Unable to load the MTTR report: {error}")
