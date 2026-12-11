from datetime import datetime, timezone

import streamlit as st


def submit_feedback(analysis_id, target, verdict, comment):
    """Keep feedback in this Streamlit session until persistent storage exists."""
    feedback_data = {
        "analysis_id": analysis_id,
        "target": target,
        "verdict": verdict,
        "comment": comment.strip(),
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }
    st.session_state.setdefault("ui_feedback", []).append(feedback_data)
    st.success("Feedback saved for this session.")


def show_feedback(analysis_id, target, key_prefix):
    comment = st.text_area(
        "Add a comment (optional)",
        placeholder="Enter your feedback...",
        key=f"{key_prefix}_comment",
    )

    columns = st.columns(3)
    for column, verdict in zip(columns, ("Useful", "Incorrect", "Unresolved")):
        with column:
            if st.button(
                verdict,
                key=f"{key_prefix}_{verdict.lower()}",
                use_container_width=True,
            ):
                submit_feedback(analysis_id, target, verdict, comment)
