
from pathlib import Path

import pandas as pd
import streamlit as st


# File paths and constants
PROJECT_ROOT = Path(__file__).resolve().parents[2]
TICKETS_FILE = PROJECT_ROOT / "data" / "tickets_all.csv"

FILTER_COLUMNS = {
    "Application": "application",
    "Category": "category",
    "Assignment Group": "assignment_group",
    "Status": "status",
    "Environment": "environment"
}


# Load historical tickets.
# Input: CSV file path.
# Output: DataFrame containing historical tickets.
@st.cache_data
def load_tickets():
    if not TICKETS_FILE.exists():
        st.error(f"Ticket dataset not found: {TICKETS_FILE}")
        return pd.DataFrame()

    return pd.read_csv(TICKETS_FILE)


# Get unique dropdown values from a CSV column.
# Input: DataFrame and column name.
# Output: List of unique non-empty values.
def get_filter_options(data, column):
    if column not in data.columns:
        return []

    return sorted(
        data[column].dropna().astype(str).unique().tolist()
    )


# Create the ticket input form.
# Input: None.
# Output: Ticket dictionary when submitted, otherwise None.
def create_ticket_form():

    data = load_tickets()

    st.subheader("Submit IT Ticket")

    with st.form("ticket_input_form"):

        title = st.text_input(
            "Ticket Title",
            placeholder="Example: VPN connection not working"
        )

        description = st.text_area(
            "Ticket Description",
            placeholder="Describe the issue in detail...",
            height=130
        )

        st.markdown("### Ticket Filters")

        col1, col2 = st.columns(2)

        selected_filters = {}

        # Application
        with col1:
            selected_filters["application"] = st.multiselect(
                "Application",
                get_filter_options(data, "application")
            )

        # Category
        with col2:
            selected_filters["category"] = st.multiselect(
                "Category",
                get_filter_options(data, "category")
            )

        col3, col4 = st.columns(2)

        # Assignment Group
        with col3:
            selected_filters["assignment_group"] = st.multiselect(
                "Assignment Group",
                get_filter_options(data, "assignment_group")
            )

        # Status
        with col4:
            selected_filters["status"] = st.multiselect(
                "Status",
                get_filter_options(data, "status")
            )

        col5, col6 = st.columns(2)

        # Environment
        with col5:
            selected_filters["environment"] = st.multiselect(
                "Environment",
                get_filter_options(data, "environment")
            )

        # Date range
        with col6:
            st.write("Date Range")

            start_date = st.date_input(
                "From",
                value=None,
                key="start_date"
            )

            end_date = st.date_input(
                "To",
                value=None,
                key="end_date"
            )

        submitted = st.form_submit_button(
            "Analyze Ticket",
            type="primary",
            use_container_width=True
        )

    if submitted:

        if not title.strip():
            st.error("Please enter a ticket title.")
            return None

        if not description.strip():
            st.error("Please enter a ticket description.")
            return None

        # Add date filters only when selected.
        if start_date and end_date:
            if start_date > end_date:
                st.error("Start date cannot be after end date.")
                return None

            selected_filters["created_at"] = {
                "from": start_date.isoformat(),
                "to": end_date.isoformat()
            }

        elif start_date:
            selected_filters["created_at"] = {
                "from": start_date.isoformat(),
                "to": None
            }

        elif end_date:
            selected_filters["created_at"] = {
                "from": None,
                "to": end_date.isoformat()
            }

        # Remove empty filters.
        selected_filters = {
            key: value
            for key, value in selected_filters.items()
            if value
        }

        ticket = {
            "title": title.strip(),
            "description": description.strip(),
            "filters": selected_filters
        }

        return ticket

    return None
