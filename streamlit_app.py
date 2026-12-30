from datetime import datetime
from pathlib import Path

import streamlit as st

from app.ui.errors import user_message

st.set_page_config(page_title="AI Marketing Analytics Assistant",
                   page_icon="📊",
                   layout="wide")

# -------------------------------------------------------------------
# START-UP
#
# Importing the app validates settings. Load the data after rendering the
# controls so source failures leave a way to recover.
# -------------------------------------------------------------------

try:
    from app.utils.data_loader import clear_campaign_data_cache, get_campaign_data
    from app.services.summary_service import generate_executive_summary
    from app.config.settings import SessionState
    from app.services.analyst_service import process_analyst_question
    from app.ui.chainlit_support import EXAMPLE_QUESTIONS
except Exception as startup_error:
    st.title("AI Marketing Analytics Assistant")
    st.error(f"The app couldn't start. {user_message(startup_error)}")
    st.stop()

# -------------------------------------------------------------------
# SESSION-STATE INITIALIZATION
#
# Streamlit reruns this entire file whenever a user interacts with
# the page. Session state preserves values between those reruns.
# -------------------------------------------------------------------

if "analytics_session" not in st.session_state:
    # Reuse the application's existing session-state model so the
    # Streamlit interface follows the same campaign-context rules
    # as the CLI application.
    st.session_state.analytics_session = SessionState()

if "executive_summary" not in st.session_state:
    # None means no summary has been generated for the active campaign.
    st.session_state.executive_summary = None

if "messages" not in st.session_state:
    # Stores the visible Ask Analyst conversation.
    st.session_state.messages = []

if "analyst_history" not in st.session_state:
    # Ask Analyst format: completed question/answer exchanges.
    st.session_state.analyst_history = []


analytics_session = st.session_state.analytics_session


def show_markdown(text: str) -> None:
    """Render model text literally: Streamlit reads text between two "$" as LaTeX, which drops dollar amounts."""
    st.markdown(text.replace("$", r"\$"))


def clear_outputs() -> None:
    """Drop the summary and conversation: they belong to the previous campaign."""
    st.session_state.executive_summary = None
    st.session_state.messages = []
    st.session_state.analyst_history = []


def handle_campaign_change() -> None:
    """Start a new analysis for the campaign chosen in the sidebar."""
    st.session_state.analytics_session.active_campaign_id = st.session_state.campaign_selector
    clear_outputs()


# -------------------------------------------------------------------
# SIDEBAR — SHARED CONTROLS
# -------------------------------------------------------------------

with st.sidebar:
    campaign_panel = st.container()
    st.divider()

    if st.button(
            "Clear conversation",
            width="stretch",
    ):
        st.session_state.messages = []
        st.session_state.analyst_history = []
        st.rerun()

    st.button(
        "Refresh data",
        key="refresh_data",
        width="stretch",
        help="Reload the campaign data.",
        on_click=clear_campaign_data_cache,
    )

    st.divider()

    st.subheader("Example questions")

    st.markdown("\n".join(f"- {question}" for question in EXAMPLE_QUESTIONS))

    st.divider()

    st.caption("Portfolio demonstration using synthetic campaign data")

# -------------------------------------------------------------------
# CAMPAIGN DATA
# -------------------------------------------------------------------

st.title("AI Marketing Analytics Assistant")
recovery_hint = "Use **Refresh data** in the sidebar to retry."
st.write(
    "Explore campaign performance, compare audiences, "
    "and generate AI-assisted insights."
)
try:
    campaign_options = get_campaign_data().unique_campaigns
except Exception as error:
    st.error(f"The campaign data couldn't load. {user_message(error)} {recovery_hint}")
    st.stop()

campaign_labels = {
    str(row.campaign_id).strip(): f"{row.campaign_id} - {row.campaign_name}"
    for row in campaign_options.dropna(subset=["campaign_id"]).itertuples(index=False)
}
if not campaign_labels:
    st.warning(f"No campaigns were found. {recovery_hint}")
    st.stop()

valid_campaign_ids = set(campaign_labels)
known_campaign_ids = st.session_state.get("known_campaign_ids")
if known_campaign_ids is not None:
    for campaign_id, label in campaign_labels.items():
        if campaign_id not in known_campaign_ids:
            st.toast(f"New campaign available: {label}")
st.session_state.known_campaign_ids = valid_campaign_ids

if analytics_session.active_campaign_id not in campaign_labels:
    if analytics_session.active_campaign_id is not None:
        clear_outputs()
        analytics_session.last_route = None
    analytics_session.active_campaign_id = next(iter(campaign_labels))
selected_campaign_id = analytics_session.active_campaign_id
if st.session_state.get("campaign_selector") not in campaign_labels:
    st.session_state.campaign_selector = selected_campaign_id

with campaign_panel:
    st.header("Campaign")
    st.selectbox(
        "Select a campaign",
        options=list(campaign_labels),
        format_func=campaign_labels.__getitem__,
        key="campaign_selector",
        on_change=handle_campaign_change,
    )
    st.caption("Active campaign")
    st.success(campaign_labels[selected_campaign_id])

# -------------------------------------------------------------------
# EXECUTIVE SUMMARY
# -------------------------------------------------------------------

if st.button("Generate executive summary"):
    with st.spinner("Generating executive summary..."):
        try:
            # Same summary as typing "Generate executive summary" in the chat.
            analysis = generate_executive_summary(selected_campaign_id)

            # Save the result so it remains visible after Streamlit reruns.
            st.session_state.executive_summary = analysis

        except Exception as error:
            # Business/data errors show their own message; AI, database and
            # unexpected errors get a friendly message (details are logged).
            st.error(f"Analyst: {user_message(error)}")

st.header("Executive summary")

# Display the saved summary, or instructions when no summary exists.
if st.session_state.executive_summary:
    show_markdown(st.session_state.executive_summary)

# -------------------------------------------------------------------
# ASK ANALYST
# -------------------------------------------------------------------

st.divider()
st.header("Ask analyst")

st.write(
    "Ask about campaign performance, segments, comparisons, "
    "portfolio insights, or visualizations."
)

# Rebuild the visible conversation from saved session-state messages.
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        show_markdown(message["content"])

        # Re-display charts from earlier answers; otherwise they disappear
        # on every rerun. User messages have no chart_path key.
        chart_path = message.get("chart_path")

        if chart_path and Path(chart_path).exists():
            st.image(chart_path)

        # Customer-level answers come from model-written SQL; show it.
        if message.get("sql"):
            with st.expander("SQL used"):
                st.code(message["sql"], language="sql")

question = st.chat_input(
    "Ask a business question about campaign performance..."
)

if question:
    # Save and immediately display the user's submitted question.
    user_chat_message = {
        "role": "user",
        "content": question,
    }

    st.session_state.messages.append(user_chat_message)

    with st.chat_message("user"):
        show_markdown(question)

    try:
        with st.spinner("Analysing..."):
            result = process_analyst_question(
                question=question,
                session_state=analytics_session,
                default_campaign_id=selected_campaign_id,
                valid_campaign_ids=valid_campaign_ids,
                conversation_history=st.session_state.analyst_history,
            )

        # Save the completed exchange in the format expected by ask_analyst().
        st.session_state.analyst_history.append(
            {
                "question": question,
                "answer": result.answer,
                "timestamp": datetime.now().strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
            }
        )

        assistant_message = {
            "role": "assistant",
            "content": result.answer,
            "chart_path": (
                str(result.chart_path)
                if result.chart_path else None
            ),
            "sql": result.sql,
        }

    except Exception as error:
        assistant_message = {
            "role": "assistant",
            "content": f"Analyst: {user_message(error)}",
            "chart_path": None,
            "sql": None,
        }

    st.session_state.messages.append(assistant_message)

    with st.chat_message("assistant"):
        show_markdown(assistant_message["content"])

        if assistant_message["chart_path"]:
            st.image(assistant_message["chart_path"])

        if assistant_message["sql"]:
            with st.expander("SQL used"):
                st.code(assistant_message["sql"], language="sql")
