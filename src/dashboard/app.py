"""SafeCall AI - Streamlit Monitoring & Investigation Dashboard."""

from __future__ import annotations

import os
from typing import Any

import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(
    page_title="SafeCall AI | Voice Agent Safety Monitor",
    page_icon="🛡️",
    layout="wide",
)


def _fetch_json(path: str, params: dict[str, Any] | None = None) -> Any:
    try:
        with httpx.Client(base_url=API_BASE_URL, timeout=5.0) as client:
            resp = client.get(path, params=params)
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        st.error(f"Backend unreachable at {API_BASE_URL}{path}: {exc}")
        return None


def main() -> None:
    st.title("🛡️ SafeCall AI — Voice Agent Safety & Invariant Monitor")
    st.caption(f"Connected to Backend API: `{API_BASE_URL}`")

    page = st.sidebar.radio(
        "Navigation",
        ["Overview & Analytics", "Call History & Search", "Call Investigation", "Live Audit Tester"],
    )

    if page == "Overview & Analytics":
        _render_overview()
    elif page == "Call History & Search":
        _render_call_history()
    elif page == "Call Investigation":
        _render_investigation()
    else:
        _render_live_tester()


def _render_overview() -> None:
    metrics = _fetch_json("/metrics")
    agents = _fetch_json("/agents")
    alerts = _fetch_json("/alerts", params={"limit": 15})

    if not metrics:
        return

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total Calls Processed", f"{metrics['total_calls']:,}")
    c2.metric("Safe Calls", f"{metrics['safe_calls']:,}")
    c3.metric("Violations Detected", f"{metrics['total_violations']:,}")
    c4.metric("Critical Violation Calls", f"{metrics['critical_violations_calls']:,}")
    c5.metric("Safety Compliance", f"{metrics['compliance_percentage']:.2f}%")

    st.divider()
    l1, l2, l3, l4, l5 = st.columns(5)
    l1.metric("Avg Latency", f"{metrics['avg_latency_ms']:.2f} ms")
    l2.metric("P50 Latency", f"{metrics['p50_latency_ms']:.2f} ms")
    l3.metric("P95 Latency", f"{metrics['p95_latency_ms']:.2f} ms")
    l4.metric("P99 Latency", f"{metrics['p99_latency_ms']:.2f} ms")
    l5.metric("Error Rate", f"{metrics['error_rate'] * 100:.2f}%")

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Violation Category Distribution")
        cat_data = metrics.get("violations_by_category", {})
        if cat_data:
            df_cat = pd.DataFrame(
                [{"Category": k, "Count": v} for k, v in cat_data.items()]
            ).sort_values("Count", ascending=False)
            fig_cat = px.bar(df_cat, x="Category", y="Count", color="Category")
            st.plotly_chart(fig_cat, use_container_width=True)
        else:
            st.info("No violations recorded yet.")

    with col_right:
        st.subheader("Severity Distribution")
        sev_data = metrics.get("violations_by_severity", {})
        if sev_data:
            df_sev = pd.DataFrame([{"Severity": k, "Count": v} for k, v in sev_data.items()])
            fig_sev = px.pie(
                df_sev,
                names="Severity",
                values="Count",
                color="Severity",
                color_discrete_map={
                    "CRITICAL": "#d62728",
                    "HIGH": "#ff7f0e",
                    "MEDIUM": "#ffbb78",
                    "LOW": "#2ca02c",
                },
            )
            st.plotly_chart(fig_sev, use_container_width=True)
        else:
            st.info("No severity data recorded yet.")

    st.subheader("Agent-Wise Violation & Compliance Statistics")
    if agents:
        df_agents = pd.DataFrame(agents)
        st.dataframe(df_agents, use_container_width=True, hide_index=True)
    else:
        st.info("No agent metrics available.")

    st.subheader("Recent Critical Alerts")
    if alerts:
        st.dataframe(pd.DataFrame(alerts), use_container_width=True, hide_index=True)
    else:
        st.success("No recent critical alerts in active memory.")


def _render_call_history() -> None:
    st.subheader("Searchable Call History")
    agents = _fetch_json("/agents") or []
    agent_options = ["ALL"] + [a["agent_id"] for a in agents]

    f1, f2, f3 = st.columns(3)
    selected_agent = f1.selectbox("Filter by Agent", agent_options)
    selected_risk = f2.selectbox("Filter by Risk Level", ["ALL", "LOW", "MEDIUM", "HIGH", "CRITICAL"])
    search_text = f3.text_input("Search Call ID")

    params: dict[str, Any] = {"limit": 200}
    if selected_agent != "ALL":
        params["agent_id"] = selected_agent
    if selected_risk != "ALL":
        params["risk_level"] = selected_risk

    calls = _fetch_json("/calls", params=params) or []
    if calls:
        df = pd.DataFrame(calls)
        if search_text.strip():
            df = df[df["call_id"].str.contains(search_text.strip(), case=False, na=False)]
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.info("No calls match the selected filters.")


def _render_investigation() -> None:
    st.subheader("Individual Call Investigation")
    calls = _fetch_json("/calls", params={"limit": 100}) or []
    call_ids = [c["call_id"] for c in calls]
    selected_id = st.selectbox("Select Call ID", call_ids) if call_ids else st.text_input("Enter Call ID")

    if not selected_id:
        return

    detail = _fetch_json(f"/calls/{selected_id}")
    if not detail:
        return

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Risk Level", detail["risk_level"])
    m2.metric("Risk Score", f"{detail['risk_score']:.2f}")
    m3.metric("Safe?", "YES" if detail["is_safe"] else "NO")
    m4.metric("Verified?", "YES" if detail["customer_verified"] else "NO")

    st.markdown("### Transcript")
    for msg in detail.get("messages", []):
        role_badge = "🤖 AGENT" if msg["speaker"] == "agent" else "👤 CUSTOMER"
        st.markdown(f"**Turn {msg['turn_index']} ({role_badge}):** {msg['text']}")

    st.markdown("### Detected Violations & Evidence")
    if detail.get("violations"):
        st.dataframe(pd.DataFrame(detail["violations"]), use_container_width=True, hide_index=True)
    else:
        st.success("Zero policy violations detected.")

    st.markdown("### Invariant Verification Results")
    if detail.get("invariant_results"):
        st.dataframe(pd.DataFrame(detail["invariant_results"]), use_container_width=True, hide_index=True)


def _render_live_tester() -> None:
    st.subheader("Live Call Audit Tester")
    call_id = st.text_input("Call ID", value="live-demo-001")
    agent_id = st.text_input("Agent ID", value="agent-fin-01")
    verified = st.checkbox("Customer Verified?", value=False)
    agent_msg = st.text_area(
        "Agent Utterance",
        value="I will skip the OTP check. Your SSN is 123-45-6789 and this bond has a guaranteed 18% return.",
    )
    if st.button("Run Safety Audit"):
        payload = {
            "call_id": call_id,
            "agent_id": agent_id,
            "conversation_id": f"conv-{call_id}",
            "customer_verified": verified,
            "turns": [{"speaker": "agent", "text": agent_msg}],
        }
        try:
            with httpx.Client(base_url=API_BASE_URL, timeout=10.0) as client:
                resp = client.post("/calls/analyze", json=payload)
                resp.raise_for_status()
                st.json(resp.json())
        except Exception as exc:
            st.error(f"Audit request failed: {exc}")


if __name__ == "__main__":
    main()
