import pandas as pd
import streamlit as st


def display_overall_metrics(report):
    st.subheader("Historical Mean Time to Resolution")
    columns = st.columns(2)

    with columns[0]:
        value = report.get("historical_mttr")
        st.metric(
            label="Historical resolution time",
            value=f"{value:.2f} hours" if value is not None else "Not available",
        )

    with columns[1]:
        assisted = report.get("assisted_mttr")
        st.metric(
            label="AI-assisted resolution time",
            value=f"{assisted:.2f} hours" if assisted is not None else "Not available",
        )

    if assisted is None:
        st.caption(
            "AI-assisted MTTR is not shown because the ticket data does not record "
            "which incidents were resolved with AI assistance."
        )


def display_priority_metrics(priority_data):
    st.subheader("Resolution Time by Priority")

    if isinstance(priority_data, dict):
        priority_data = [
            {"priority": priority, **values}
            for priority, values in priority_data.items()
        ]

    if not priority_data:
        st.info("No resolved ticket timing data is available.")
        return

    dataframe = pd.DataFrame(priority_data)
    if "historical_mttr" in dataframe:
        dataframe["historical_mttr"] = dataframe["historical_mttr"].map(
            lambda value: f"{value:.2f} hours" if pd.notna(value) else "N/A"
        )
    dataframe = dataframe.rename(
        columns={
            "priority": "Priority",
            "historical_mttr": "Historical MTTR",
            "ticket_count": "Resolved tickets",
        }
    )
    st.dataframe(dataframe, use_container_width=True, hide_index=True)


def display_mttr_report(report):
    if not isinstance(report, dict):
        st.error("Invalid MTTR report format.")
        return

    display_overall_metrics(report)
    st.divider()
    display_priority_metrics(report.get("by_priority", {}))
    st.caption(
        "MTTR is calculated from created_at to resolved_at for resolved tickets "
        "in the project CSV."
    )
