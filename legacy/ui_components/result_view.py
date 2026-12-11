
import streamlit as st

from components.feedback import show_feedback


# Confidence threshold
CONFIDENCE_LIMIT = 0.6


# Display one classification label and its confidence.
# Input: Label name, predicted value and confidence.
# Output: Streamlit classification display.
def show_classification_item(label, value, confidence):

    confidence = float(confidence or 0)

    st.markdown(f"**{label}:** {value}")

    st.progress(
        min(max(confidence, 0.0), 1.0)
    )

    st.caption(f"Confidence: {confidence:.0%}")

    if confidence < CONFIDENCE_LIMIT:
        st.warning("Please confirm this prediction.")


# Display classification labels.
# Input: Complete analysis result dictionary.
# Output: Category, subcategory, priority and assignment group.
def show_labels(result):

    st.subheader("Ticket Classification")

    classification = result.get("classification", {})
    confidence = classification.get("confidence", {})

    fields = [
        ("Category", "category"),
        ("Subcategory", "subcategory"),
        ("Priority", "priority"),
        ("Assignment Group", "assignment_group")
    ]

    columns = st.columns(4)

    for column, (label, key) in zip(columns, fields):

        with column:
            show_classification_item(
                label,
                classification.get(key, "Unknown"),
                confidence.get(key, 0)
            )


# Display analysis outcome.
# Input: Complete analysis result dictionary.
# Output: Coloured outcome message.
def show_outcome(result):

    st.subheader("Analysis Outcome")

    outcome = result.get("outcome", "")

    outcome_messages = {
        "answered": (
            "success",
            "Analysis completed. Recommendation available."
        ),
        "multiple_paths": (
            "info",
            "Multiple possible resolution paths identified."
        ),
        "needs_clarification": (
            "warning",
            "Additional information is required."
        ),
        "needs_human_review": (
            "error",
            "Human review is required."
        )
    }

    message = outcome_messages.get(
        outcome,
        ("warning", "Unknown analysis outcome.")
    )

    status, description = message

    if status == "success":
        st.success(description)

    elif status == "info":
        st.info(description)

    elif status == "warning":
        st.warning(description)

    else:
        st.error(description)


# Display one recommendation path.
# Input: Recommendation path dictionary and path number.
# Output: Root cause, resolution steps and evidence cards.
def show_recommendation_path(path, path_number):

    st.markdown(f"### Resolution Path {path_number}")

    st.markdown(
        f"**Root Cause:** {path.get('root_cause', 'Not available')}"
    )

    st.markdown("**Recommended Resolution Steps**")

    steps = path.get("steps", [])

    if steps:
        for step in steps:
            st.markdown(f"- {step}")
    else:
        st.info("No resolution steps available.")

    evidence_list = path.get("evidence", [])

    st.markdown("**Supporting Evidence**")

    if not evidence_list:
        st.info("No supporting evidence available.")

    for index, evidence in enumerate(evidence_list):

        ticket_id = evidence.get("ticket_id", "Unknown")

        with st.expander(f"Evidence: {ticket_id}"):

            st.markdown(
                f"**Ticket ID:** {ticket_id}"
            )

            st.markdown(
                f"**Quote:** {evidence.get('quote', 'Not available')}"
            )

            st.markdown(
                f"**Reason:** {evidence.get('reason', 'Not available')}"
            )


# Display recommendations and supporting evidence.
# Input: Complete analysis result dictionary.
# Output: Recommendation paths or clarification message.
def show_recommendation(result):

    st.subheader("AI Recommendation")

    outcome = result.get("outcome")

    recommendation = result.get("recommendation", {})

    # Case 1: Clarification required
    if outcome == "needs_clarification":

        question = recommendation.get(
            "clarifying_question"
        )

        st.warning("Please provide additional information.")

        if question:
            st.info(question)

        return

    # Case 2: Human review required
    if outcome == "needs_human_review":

        st.error(
            "Please send this ticket to the assignment group "
            "for human review."
        )

        return

    # Case 3: Answered or multiple possible paths
    if outcome not in ("answered", "multiple_paths"):
        return

    paths = recommendation.get("paths", [])

    if not paths:
        st.info("No recommendation paths available.")
        return

    # Display overall recommendation confidence.
    confidence = recommendation.get("confidence")

    if confidence:
        st.caption(f"Recommendation confidence: {confidence}")

    # Show up to three paths.
    for index, path in enumerate(paths[:3], start=1):

        show_recommendation_path(path, index)

    # Feedback for the overall recommendation.
    st.markdown("#### Feedback on Recommendation")

    analysis_id = result.get("analysis_id")

    show_feedback(
        analysis_id=analysis_id,
        target="recommendation",
        key_prefix="recommendation"
    )


# Display similar historical tickets.
# Input: Complete analysis result dictionary.
# Output: Similar ticket table and feedback controls.
def show_similar(result):

    st.subheader("Similar Historical Tickets")

    similar_tickets = result.get("similar", [])

    if not similar_tickets:
        st.info("No similar tickets found.")
        return

    analysis_id = result.get("analysis_id")

    for index, ticket in enumerate(similar_tickets):

        ticket_id = ticket.get("ticket_id", "Unknown")
        status = ticket.get("status", "Unknown")

        # Display warning for open tickets.
        if status.lower() == "open":
            st.warning(
                f"{ticket_id}: possible duplicate of an open incident"
            )

        with st.expander(
            f"{ticket_id} - {ticket.get('title', 'No title')}",
            expanded=True
        ):

            col1, col2 = st.columns(2)

            with col1:
                st.write(f"**Status:** {status}")
                st.write(
                    f"**Cause:** {ticket.get('cause_label', 'Unknown')}"
                )

            with col2:
                st.write(
                    f"**BM25 Rank:** {ticket.get('bm25_rank', 'N/A')}"
                )
                st.write(
                    f"**Vector Rank:** {ticket.get('vector_rank', 'N/A')}"
                )
                st.write(
                    f"**Fused Score:** {ticket.get('fused_score', 'N/A')}"
                )
                st.write(
                    f"**Rerank Score:** {ticket.get('rerank_score', 'N/A')}"
                )

            st.markdown("**Ticket Feedback**")

            show_feedback(
                analysis_id=analysis_id,
                target=ticket_id,
                key_prefix=f"similar_{index}"
            )


# Display the complete analysis result.
# Input: Complete analysis result dictionary.
# Output: Full analysis interface.
def display_result(result):

    if not isinstance(result, dict):
        st.error("Invalid analysis result.")
        return

    show_labels(result)

    st.divider()

    show_outcome(result)

    st.divider()

    show_recommendation(result)

    st.divider()

    show_similar(result)
