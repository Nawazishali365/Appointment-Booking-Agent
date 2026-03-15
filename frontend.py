"""
frontend.py — Dental Clinic Voice Agent Dashboard
Streamlit app for clinic staff to manage appointments and configure VAPI.

Run with:
    streamlit run frontend.py
"""

import streamlit as st
import requests
import json
import os
from datetime import date, timedelta
from typing import Optional
import pandas as pd
import time

# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────

API_URL      = os.environ.get("API_URL",      "http://localhost:8000")
VAPI_API_URL = "https://api.vapi.ai"
VAPI_API_KEY = os.environ.get("VAPI_API_KEY", "")

st.set_page_config(
    page_title="Smile Dental — Voice Agent",
    page_icon="🦷",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ─────────────────────────────────────────────
# Global styles  — refined clinical + modern
# ─────────────────────────────────────────────

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Serif+Display:ital@0;1&family=DM+Sans:wght@300;400;500;600&display=swap');

/* ── base ── */
html, body, [class*="css"] {
    font-family: 'DM Sans', sans-serif;
}

/* ── sidebar ── */
[data-testid="stSidebar"] {
    background: linear-gradient(160deg, #0f1b2d 0%, #1a3a5c 100%);
    border-right: 1px solid #2a5080;
}
[data-testid="stSidebar"] * { color: #c8ddf0 !important; }
[data-testid="stSidebar"] .stRadio label { color: #c8ddf0 !important; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h1,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h2,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h3 {
    color: #ffffff !important;
}

/* ── metric cards ── */
[data-testid="stMetric"] {
    background: #f0f7ff;
    border: 1px solid #c2ddf9;
    border-radius: 12px;
    padding: 16px 20px;
}
[data-testid="stMetricValue"] { color: #0d3b70 !important; font-weight: 600; }
[data-testid="stMetricLabel"] { color: #557a9e !important; font-size: 13px; }

/* ── page headers ── */
.page-header {
    font-family: 'DM Serif Display', serif;
    font-size: 2rem;
    color: #0d3b70;
    border-bottom: 3px solid #2a90d4;
    padding-bottom: 8px;
    margin-bottom: 24px;
}

/* ── status badges ── */
.badge {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 99px;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.5px;
}
.badge-confirmed  { background: #d1fae5; color: #065f46; }
.badge-cancelled  { background: #fee2e2; color: #7f1d1d; }
.badge-completed  { background: #e0f2fe; color: #0c4a6e; }
.badge-no_show    { background: #fef9c3; color: #713f12; }

/* ── info box ── */
.info-box {
    background: #eff8ff;
    border-left: 4px solid #2a90d4;
    border-radius: 0 8px 8px 0;
    padding: 14px 18px;
    margin: 12px 0;
    font-size: 14px;
    color: #1e3a5f;
}

/* ── code blocks ── */
.stCodeBlock { border-radius: 10px !important; }

/* ── tabs ── */
[data-baseweb="tab-list"] { border-bottom: 2px solid #c2ddf9; }
[data-baseweb="tab"] { font-family: 'DM Sans', sans-serif !important; font-weight: 500; }
[aria-selected="true"] { color: #2a90d4 !important; }

/* ── buttons ── */
.stButton > button {
    border-radius: 8px !important;
    font-weight: 500 !important;
    transition: all .2s !important;
}
.stButton > button:hover { transform: translateY(-1px); box-shadow: 0 4px 12px rgba(42,144,212,.3); }

/* ── dataframe ── */
[data-testid="stDataFrame"] { border-radius: 10px; overflow: hidden; }
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────
# API helpers
# ─────────────────────────────────────────────

def api(method: str, path: str, **kwargs):
    try:
        r = getattr(requests, method)(f"{API_URL}{path}", timeout=8, **kwargs)
        r.raise_for_status()
        return r.json(), None
    except requests.exceptions.ConnectionError:
        return None, "❌ Cannot reach backend. Is `uvicorn backend:app` running?"
    except requests.exceptions.HTTPError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except Exception:
            detail = str(e)
        return None, f"API error: {detail}"
    except Exception as e:
        return None, str(e)


def badge(status: str) -> str:
    return f'<span class="badge badge-{status}">{status.upper()}</span>'


def vapi_request(method: str, path: str, **kwargs):
    if not VAPI_API_KEY:
        return None, "VAPI_API_KEY not set"
    try:
        headers = {"Authorization": f"Bearer {VAPI_API_KEY}", "Content-Type": "application/json"}
        r = getattr(requests, method)(f"{VAPI_API_URL}{path}", headers=headers, timeout=10, **kwargs)
        r.raise_for_status()
        return r.json(), None
    except Exception as e:
        return None, str(e)


# ─────────────────────────────────────────────
# Sidebar navigation
# ─────────────────────────────────────────────

with st.sidebar:
    st.markdown("## 🦷 Smile Dental")
    st.markdown("### Voice Agent Dashboard")
    st.divider()

    page = st.radio(
        "Navigate",
        ["📊 Dashboard", "📅 Appointments", "👨‍⚕️ Doctors & Availability",
         "📞 Call Logs", "⚙️ VAPI Configuration", "🔧 Manual Booking"],
        label_visibility="collapsed"
    )

    st.divider()
    st.markdown("**Backend URL**")
    backend_url = st.text_input("API URL", value=API_URL, key="api_url_input")
    if backend_url != API_URL:
        os.environ["API_URL"] = backend_url
        API_URL = backend_url

    data, err = api("get", "/health")
    if data:
        st.success("🟢 Backend connected")
    else:
        st.error("🔴 Backend offline")

    st.markdown("---")
    st.caption("Powered by VAPI · FastAPI · Claude")


# ─────────────────────────────────────────────
# Page: Dashboard
# ─────────────────────────────────────────────

if page == "📊 Dashboard":
    st.markdown('<div class="page-header">📊 Dashboard</div>', unsafe_allow_html=True)

    stats, err = api("get", "/stats")
    if err:
        st.error(err)
    else:
        c1, c2, c3, c4, c5, c6 = st.columns(6)
        c1.metric("📋 Total",      stats["total"])
        c2.metric("✅ Confirmed",  stats["confirmed"])
        c3.metric("❌ Cancelled",  stats["cancelled"])
        c4.metric("✔️ Completed",  stats["completed"])
        c5.metric("📅 Today",      stats["today"])
        c6.metric("👨‍⚕️ Doctors",   stats["doctors"])

    st.markdown("---")

    col1, col2 = st.columns([3, 2])

    with col1:
        st.markdown("#### Upcoming Appointments")
        today      = str(date.today())
        next_week  = str(date.today() + timedelta(days=7))
        appts, err = api("get", f"/appointments?status=confirmed&date_from={today}&date_to={next_week}")
        if err:
            st.error(err)
        elif not appts:
            st.info("No upcoming appointments in the next 7 days.")
        else:
            df = pd.DataFrame(appts)[["appointment_date", "appointment_time",
                                       "patient_name", "doctor_name", "reason", "status"]]
            df.columns = ["Date", "Time", "Patient", "Doctor", "Reason", "Status"]
            st.dataframe(df, use_container_width=True, hide_index=True)

    with col2:
        st.markdown("#### Today's Schedule")
        today_appts, _ = api("get", f"/appointments?status=confirmed&date_from={today}&date_to={today}")
        if today_appts:
            for a in today_appts:
                with st.container():
                    st.markdown(
                        f"**{a['appointment_time']}** — {a['patient_name']}  \n"
                        f"_{a['doctor_name']}_ · {a['reason'] or 'No reason specified'}",
                    )
                    st.divider()
        else:
            st.info("No appointments today.")


# ─────────────────────────────────────────────
# Page: Appointments
# ─────────────────────────────────────────────

elif page == "📅 Appointments":
    st.markdown('<div class="page-header">📅 Appointments</div>', unsafe_allow_html=True)

    # Filters
    f1, f2, f3, f4, f5 = st.columns([2, 2, 2, 2, 3])
    status_f   = f1.selectbox("Status",    ["All", "confirmed", "cancelled", "completed", "no_show"])
    df_from    = f2.date_input("From",     value=date.today() - timedelta(days=7))
    df_to      = f3.date_input("To",       value=date.today() + timedelta(days=30))
    doctors, _ = api("get", "/doctors")
    doc_opts   = {d["name"]: d["id"] for d in (doctors or [])}
    doc_sel    = f4.selectbox("Doctor",    ["All"] + list(doc_opts.keys()))
    search_q   = f5.text_input("Search patient / reason", placeholder="Start typing...")

    params = f"date_from={df_from}&date_to={df_to}"
    if status_f != "All":
        params += f"&status={status_f}"
    if doc_sel != "All":
        params += f"&doctor_id={doc_opts[doc_sel]}"
    if search_q:
        params += f"&search={search_q}"

    appts, err = api("get", f"/appointments?{params}")
    if err:
        st.error(err)
    elif not appts:
        st.info("No appointments match your filters.")
    else:
        df = pd.DataFrame(appts)
        display_cols = ["id", "appointment_date", "appointment_time",
                        "patient_name", "patient_phone", "doctor_name",
                        "doctor_specialty", "reason", "status"]
        df = df[[c for c in display_cols if c in df.columns]]
        df.columns = [c.replace("_", " ").title() for c in df.columns]
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.caption(f"Showing {len(appts)} appointment(s)")

        # Export
        csv = df.to_csv(index=False).encode()
        st.download_button("⬇️ Export CSV", csv, "appointments.csv", "text/csv")

    st.markdown("---")
    st.markdown("#### ❌ Quick Cancel")
    qc1, qc2, qc3 = st.columns([2, 2, 1])
    cancel_name = qc1.text_input("Patient Name")
    cancel_date = qc2.date_input("Appointment Date", key="cancel_date")
    if qc3.button("Cancel Appointment", type="primary"):
        result, err = api("post", "/appointments/cancel",
                          json={"patient_name": cancel_name,
                                "appointment_date": str(cancel_date)})
        if err:
            st.error(err)
        elif result and result.get("success"):
            st.success(result["message"])
        else:
            st.warning(result["message"] if result else "Unknown error")


# ─────────────────────────────────────────────
# Page: Doctors & Availability
# ─────────────────────────────────────────────

elif page == "👨‍⚕️ Doctors & Availability":
    st.markdown('<div class="page-header">👨‍⚕️ Doctors & Availability</div>', unsafe_allow_html=True)

    doctors, err = api("get", "/doctors")
    if err:
        st.error(err)
    elif doctors:
        df = pd.DataFrame(doctors)[["id", "name", "specialty", "email", "phone"]]
        df.columns = ["ID", "Name", "Specialty", "Email", "Phone"]
        st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown("#### 🔍 Check Availability")
    a1, a2, a3 = st.columns([2, 2, 1])
    doc_names  = {d["name"]: d["id"] for d in (doctors or [])}
    sel_doc    = a1.selectbox("Doctor", list(doc_names.keys()))
    check_date = a2.date_input("Date", value=date.today() + timedelta(days=1))

    if a3.button("Check", type="primary"):
        doc_id      = doc_names[sel_doc]
        avail, err  = api("get", f"/doctors/{doc_id}/availability?date={check_date}")
        if err:
            st.error(err)
        elif avail:
            if avail.get("available"):
                st.success(avail["message"])
                slots = avail.get("slots", [])
                cols  = st.columns(min(len(slots), 6))
                for i, slot in enumerate(slots):
                    cols[i % 6].markdown(
                        f"<div style='background:#d1fae5;border-radius:8px;"
                        f"padding:6px 12px;text-align:center;font-weight:600;"
                        f"color:#065f46;margin:4px;font-size:15px'>{slot}</div>",
                        unsafe_allow_html=True
                    )
            else:
                st.warning(avail["message"])
                booked = avail.get("booked", [])
                if booked:
                    st.markdown("**Booked slots:**  " + "  ·  ".join(booked))


# ─────────────────────────────────────────────
# Page: Call Logs
# ─────────────────────────────────────────────

elif page == "📞 Call Logs":
    st.markdown('<div class="page-header">📞 Call Logs</div>', unsafe_allow_html=True)

    logs, err = api("get", "/call-logs?limit=100")
    if err:
        st.error(err)
    elif not logs:
        st.info("No call logs yet. Logs appear after VAPI calls trigger the webhook.")
    else:
        df = pd.DataFrame(logs)
        cols = ["created_at", "vapi_call_id", "caller_number", "action", "outcome", "appointment_id"]
        df   = df[[c for c in cols if c in df.columns]]
        df.columns = [c.replace("_", " ").title() for c in df.columns]
        st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown("#### 📡 Live Webhook Test")
    st.markdown(
        '<div class="info-box">Send a simulated VAPI tool-call to your backend to test the webhook without a real phone call.</div>',
        unsafe_allow_html=True
    )

    tool_choice = st.selectbox("Tool", ["check_doctor_availability", "book_appointment", "cancel_appointment", "list_doctors"])

    default_args = {
        "check_doctor_availability": {"appointment_date": str(date.today() + timedelta(days=1))},
        "book_appointment":          {"patient_name": "Test Patient", "appointment_date": str(date.today() + timedelta(days=1)), "appointment_time": "10:00", "doctor_id": 1, "reason": "Checkup"},
        "cancel_appointment":        {"patient_name": "Alice Johnson",  "appointment_date": str(date.today() + timedelta(days=1))},
        "list_doctors":              {}
    }
    args_json = st.text_area("Arguments (JSON)", value=json.dumps(default_args[tool_choice], indent=2), height=140)

    if st.button("▶️ Send Test Webhook", type="primary"):
        try:
            args = json.loads(args_json)
            payload = {
                "message": {
                    "type": "tool-calls",
                    "toolCalls": [{"id": "test-001", "function": {"name": tool_choice, "arguments": json.dumps(args)}}]
                }
            }
            result, err = None, None
            try:
                r = requests.post(f"{API_URL}/vapi/webhook", json=payload, timeout=10)
                result = r.json()
            except Exception as e:
                err = str(e)

            if err:
                st.error(err)
            else:
                st.success("Webhook response received:")
                # Parse the inner result string
                for res in result.get("results", []):
                    inner = json.loads(res.get("result", "{}"))
                    st.json(inner)
        except json.JSONDecodeError:
            st.error("Invalid JSON in arguments.")


# ─────────────────────────────────────────────
# Page: VAPI Configuration
# ─────────────────────────────────────────────

elif page == "⚙️ VAPI Configuration":
    st.markdown('<div class="page-header">⚙️ VAPI Configuration</div>', unsafe_allow_html=True)

    tab1, tab2, tab3 = st.tabs(["🔑 Credentials & Setup", "🤖 Assistant Config", "📋 Setup Guide"])

    with tab1:
        st.markdown("### Environment Variables")
        st.markdown(
            '<div class="info-box">Set these variables before starting the backend server. '
            'They are used for VAPI integration and webhook security.</div>',
            unsafe_allow_html=True
        )

        vars_md = {
            "VAPI_API_KEY":      "Your VAPI private API key (from dashboard.vapi.ai)",
            "VAPI_SECRET":       "Webhook secret for signature verification",
            "VAPI_ASSISTANT_ID": "ID of the assistant created on VAPI",
            "VAPI_PHONE_ID":     "ID of the VAPI phone number",
            "PUBLIC_URL":        "Public URL of your backend (used for VAPI serverUrl)",
            "API_URL":           "URL of the FastAPI backend (default: http://localhost:8000)",
        }
        for var, desc in vars_md.items():
            c1, c2 = st.columns([1, 2])
            c1.code(var)
            c2.caption(desc)

        st.markdown("#### Quick-start `.env` template")
        env_template = "\n".join([f"{v}=your_{v.lower()}_here" for v in vars_md])
        st.code(env_template, language="bash")
        st.download_button("⬇️ Download .env template", env_template, ".env.template", "text/plain")

        st.markdown("---")
        st.markdown("### VAPI API Status")
        vapi_key_input = st.text_input("Enter VAPI API Key to verify", type="password",
                                        value=VAPI_API_KEY, key="vapi_key_check")
        if st.button("🔍 Verify VAPI Key"):
            if not vapi_key_input:
                st.warning("Please enter a VAPI API key.")
            else:
                try:
                    r = requests.get(
                        f"{VAPI_API_URL}/assistant",
                        headers={"Authorization": f"Bearer {vapi_key_input}"},
                        timeout=8
                    )
                    if r.status_code == 200:
                        assistants = r.json()
                        st.success(f"✅ Key valid! Found {len(assistants)} assistant(s).")
                        if assistants:
                            for a in assistants[:5]:
                                st.markdown(f"- **{a.get('name', 'Unnamed')}** — ID: `{a.get('id')}`")
                    else:
                        st.error(f"Invalid key or API error: {r.status_code}")
                except Exception as e:
                    st.error(f"Connection failed: {e}")

    with tab2:
        st.markdown("### Assistant Configuration JSON")
        st.markdown(
            '<div class="info-box">Copy this JSON and paste it when creating your assistant in the VAPI dashboard, '
            'or use the button below to push it directly via the VAPI API.</div>',
            unsafe_allow_html=True
        )

        config_data, err = api("get", "/vapi/assistant-config")
        if err:
            st.error(err)
        else:
            config_str = json.dumps(config_data, indent=2)
            st.code(config_str, language="json")
            st.download_button("⬇️ Download config JSON", config_str,
                               "vapi_assistant_config.json", "application/json")

            st.markdown("---")
            st.markdown("#### 🚀 Update Your Existing Assistant (Anna)")
            st.markdown(
                '<div class="info-box">This will <strong>PATCH</strong> your existing Anna assistant '
                '(ec55c8f7-5045-41f4-886b-166294d73cab) — adding the tools and system prompt '
                'without changing her voice or name.</div>',
                unsafe_allow_html=True
            )
            deploy_key = st.text_input("VAPI API Key", type="password", value=VAPI_API_KEY, key="deploy_key")
            public_url = st.text_input("Your Public Backend URL (ngrok)",
                                       placeholder="https://abc123.ngrok-free.app",
                                       help="VAPI will POST tool calls to this URL + /vapi/webhook")
            assistant_id = st.text_input("Assistant ID",
                                          value="ec55c8f7-5045-41f4-886b-166294d73cab",
                                          help="Your existing Anna assistant ID on VAPI")

            if st.button("🚀 Update Anna on VAPI", type="primary"):
                if not deploy_key:
                    st.error("Enter your VAPI API key above.")
                elif not public_url:
                    st.error("Enter the ngrok public URL for your backend.")
                elif not assistant_id:
                    st.error("Enter your assistant ID.")
                else:
                    # Only patch the fields we control — preserves voice, name, etc.
                    patch_payload = {
                        "model":     config_data["model"],
                        "serverUrl": f"{public_url.rstrip('/')}/vapi/webhook",
                        "backgroundDenoisingEnabled": True,
                        "silenceTimeoutSeconds": 30,
                    }
                    try:
                        r = requests.patch(
                            f"{VAPI_API_URL}/assistant/{assistant_id}",
                            headers={"Authorization": f"Bearer {deploy_key}",
                                     "Content-Type": "application/json"},
                            json=patch_payload,
                            timeout=15
                        )
                        if r.status_code in (200, 201):
                            resp = r.json()
                            st.success(f"✅ Anna updated successfully!")
                            st.markdown(
                                f'<div class="info-box">✅ Server URL set to: '
                                f'<code>{public_url.rstrip("/")}/vapi/webhook</code><br>'
                                f'✅ Tools and system prompt injected into Anna.<br>'
                                f'Anna will now handle bookings, cancellations, and availability checks.</div>',
                                unsafe_allow_html=True
                            )
                            with st.expander("Full VAPI response"):
                                st.json(resp)
                        else:
                            st.error(f"VAPI API error {r.status_code}: {r.text}")
                            if r.status_code == 400:
                                st.info("💡 Tip: If the error mentions a voice, make sure voiceId exists in your VAPI account.")
                    except Exception as e:
                        st.error(f"Failed to connect to VAPI: {e}")

    with tab3:
        st.markdown("### 📋 Complete Setup Guide")
        steps = [
            ("1. Install dependencies",
             "```bash\npip install fastapi uvicorn streamlit requests pydantic\n```"),
            ("2. Configure environment variables",
             "Create a `.env` file (download template in Credentials tab) and populate it with your keys."),
            ("3. Start the backend",
             "```bash\nuvicorn backend:app --reload --port 8000\n```"),
            ("4. Expose backend publicly (local dev)",
             "```bash\n# Install ngrok first: https://ngrok.com\nngrok http 8000\n# Copy the https://xxx.ngrok.io URL\n```"),
            ("5. Deploy the VAPI assistant",
             "Paste your ngrok URL in the **Assistant Config** tab and click **Create / Update Assistant**."),
            ("6. Assign a phone number in VAPI",
             "In the VAPI dashboard, go to **Phone Numbers** → assign the assistant you just created."),
            ("7. Test with the webhook tester",
             "Use the **Call Logs** tab → Live Webhook Test to simulate tool calls without calling."),
            ("8. Make a real call",
             "Call your VAPI phone number and speak naturally — Aria will book or cancel appointments!"),
        ]
        for title, body in steps:
            with st.expander(title, expanded=False):
                st.markdown(body)

        st.markdown("---")
        st.markdown("### 🎙️ Tuning Tips for Better UX")
        tips = {
            "Latency":          "Use Deepgram Nova-2 transcriber + Claude Sonnet for the best latency-quality balance.",
            "Voice":            "ElevenLabs 'Rachel' voice is warm and professional. Try 'Elli' for a more energetic tone.",
            "Silence timeout":  "30 seconds is safe; reduce to 20 for faster hang-ups on silence.",
            "First message":    "Keep it under 15 words — callers hang up if the greeting is too long.",
            "Tool descriptions": "Be very specific in tool descriptions — the model uses them for routing decisions.",
            "Error handling":   "Always return `{'success': false, 'message': '...'}` so Aria can relay the issue clearly.",
            "Specialty routing": "Let patients say a specialty ('I need a braces check') and use `list_doctors` + filter.",
        }
        for k, v in tips.items():
            st.markdown(f"**{k}:** {v}")


# ─────────────────────────────────────────────
# Page: Manual Booking
# ─────────────────────────────────────────────

elif page == "🔧 Manual Booking":
    st.markdown('<div class="page-header">🔧 Manual Booking</div>', unsafe_allow_html=True)
    st.caption("Book or manage appointments directly from the dashboard (without a voice call).")

    tab1, tab2 = st.tabs(["📝 Book Appointment", "❌ Cancel Appointment"])

    with tab1:
        doctors, _ = api("get", "/doctors")
        doc_map    = {d["name"]: d["id"] for d in (doctors or [])}

        with st.form("manual_book"):
            c1, c2 = st.columns(2)
            patient_name  = c1.text_input("Patient Full Name *")
            patient_phone = c2.text_input("Phone Number")
            c3, c4  = st.columns(2)
            sel_doc = c3.selectbox("Doctor *", list(doc_map.keys()))
            reason  = c4.text_input("Reason for Visit *")
            c5, c6  = st.columns(2)
            appt_date = c5.date_input("Appointment Date *", value=date.today() + timedelta(days=1))
            notes     = c6.text_area("Notes", height=68)

            # Fetch availability for selected doctor + date
            if sel_doc and appt_date:
                avail, _ = api("get", f"/doctors/{doc_map[sel_doc]}/availability?date={appt_date}")
                slots = avail.get("slots", []) if avail else []
            else:
                slots = []

            appt_time = st.selectbox("Available Time Slot *", slots if slots else ["(no slots — check date)"])
            submitted = st.form_submit_button("✅ Book Appointment", type="primary")

        if submitted:
            if not patient_name or not reason or not slots:
                st.error("Please fill in all required fields and choose a valid time slot.")
            else:
                result, err = api("post", "/appointments", json={
                    "patient_name":     patient_name,
                    "appointment_date": str(appt_date),
                    "appointment_time": appt_time,
                    "doctor_id":        doc_map[sel_doc],
                    "reason":           reason,
                    "patient_phone":    patient_phone,
                    "notes":            notes,
                })
                if err:
                    st.error(err)
                elif result and result.get("success"):
                    st.success(result["message"])
                    st.balloons()
                else:
                    st.warning(result["message"] if result else "Unknown error")

    with tab2:
        st.markdown("Cancel an existing confirmed appointment.")
        with st.form("manual_cancel"):
            cc1, cc2 = st.columns(2)
            c_name = cc1.text_input("Patient Full Name *")
            c_date = cc2.date_input("Appointment Date *")
            cancel_submitted = st.form_submit_button("❌ Cancel Appointment", type="primary")

        if cancel_submitted:
            if not c_name:
                st.error("Patient name is required.")
            else:
                result, err = api("post", "/appointments/cancel",
                                  json={"patient_name": c_name, "appointment_date": str(c_date)})
                if err:
                    st.error(err)
                elif result and result.get("success"):
                    st.success(result["message"])
                else:
                    st.warning(result["message"] if result else "Unknown error")