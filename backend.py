"""
backend.py — Dental Clinic AI Voice Agent
FastAPI server that handles VAPI tool-call webhooks and exposes
REST endpoints for the Streamlit dashboard.

Run with:
    uvicorn backend:app --reload --port 8000
"""

import os
import json
import hmac
import hashlib
import logging
from datetime import date, timedelta
from typing import Optional, Any

from fastapi import FastAPI, Request, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import database as db

# ─────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────

VAPI_SECRET      = os.environ.get("VAPI_SECRET", "")          # Webhook secret from VAPI dashboard
VAPI_API_KEY     = os.environ.get("VAPI_API_KEY", "")          # Your VAPI private API key
VAPI_PHONE_ID    = os.environ.get("VAPI_PHONE_ID", "")         # VAPI phone number ID
VAPI_ASSISTANT_ID = os.environ.get("VAPI_ASSISTANT_ID", "")   # VAPI assistant ID

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# App
# ─────────────────────────────────────────────

app = FastAPI(
    title="Dental Clinic Voice Agent API",
    description="Backend for the VAPI-powered dental appointment booking assistant",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    db.init_db()
    logger.info("✅ Database ready")


# ─────────────────────────────────────────────
# Signature verification (optional but recommended)
# ─────────────────────────────────────────────

def verify_vapi_signature(request_body: bytes, x_vapi_secret: Optional[str] = None) -> bool:
    if not VAPI_SECRET:
        return True   # Skip if secret not configured
    if not x_vapi_secret:
        return False
    expected = hmac.new(VAPI_SECRET.encode(), request_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, x_vapi_secret)


# ─────────────────────────────────────────────
# VAPI tool-call dispatcher
# ─────────────────────────────────────────────

def handle_tool_call(tool_name: str, args: dict) -> Any:
    """Route a VAPI function call to the correct DB operation."""

    # ── check_doctor_availability ───────────────────────────────
    if tool_name == "check_doctor_availability":
        doctor_id  = args.get("doctor_id")
        appt_date  = args.get("appointment_date")
        specialty  = args.get("specialty")

        # Hard guard — if no date was provided, stop the loop immediately
        if not appt_date:
            return {
                "success": False,
                "action":  "ask_patient",
                "message": "STOP. Do not call this tool again. You are missing the appointment date. "
                           "Ask the patient: 'What date works best for you?' — then call this tool once you have their answer."
            }
        if specialty and not doctor_id:
            results = db.check_availability_by_specialty(specialty, appt_date)
            available = [r for r in results if r["available"]]
            if not available:
                return {
                    "success": False,
                    "message": f"No {specialty} doctors are available on {appt_date}."
                }
            summary = "; ".join(
                f"{r['doctor']['name']}: {', '.join(r['slots'][:4])}"
                for r in available
            )
            return {
                "success": True,
                "message": f"Available {specialty} doctors on {appt_date}: {summary}",
                "doctors": available
            }

        if not doctor_id:
            doctors = db.get_all_doctors()
            results = []
            for d in doctors:
                avail = db.check_availability(d["id"], appt_date)
                if avail["available"]:
                    results.append({
                        "doctor_id":   d["id"],
                        "doctor_name": d["name"],
                        "specialty":   d["specialty"],
                        "slots":       avail["slots"][:6]
                    })
            if not results:
                return {"success": False, "message": f"No doctors available on {appt_date}."}
            summary = "; ".join(f"{r['doctor_name']} ({r['specialty']}): {', '.join(r['slots'][:3])}"
                                for r in results)
            return {"success": True, "message": f"Available doctors on {appt_date}: {summary}",
                    "doctors": results}

        return db.check_availability(int(doctor_id), appt_date)

    # ── book_appointment ────────────────────────────────────────
    elif tool_name == "book_appointment":
        required = ["patient_name", "appointment_date", "appointment_time", "doctor_id"]
        missing  = [k for k in required if not args.get(k)]
        if missing:
            return {
                "success": False,
                "message": f"Missing required information: {', '.join(missing)}."
            }
        return db.book_appointment(
            patient_name     = args["patient_name"],
            appointment_date = args["appointment_date"],
            appointment_time = args["appointment_time"],
            doctor_id        = int(args["doctor_id"]),
            reason           = args.get("reason", ""),
            patient_phone    = args.get("patient_phone", ""),
            notes            = args.get("notes", "")
        )

    # ── cancel_appointment ──────────────────────────────────────
    elif tool_name == "cancel_appointment":
        patient_name    = args.get("patient_name")
        appointment_date = args.get("appointment_date")
        if not patient_name or not appointment_date:
            return {
                "success": False,
                "message": "I need your full name and the date of the appointment to cancel it."
            }
        return db.cancel_appointment(patient_name, appointment_date)

    # ── list_doctors ────────────────────────────────────────────
    elif tool_name == "list_doctors":
        specialty = args.get("specialty", "")
        doctors = db.get_all_doctors()
        if specialty:
            doctors = [d for d in doctors if specialty.lower() in d["specialty"].lower()]
        if not doctors:
            return {"success": False, "message": "No doctors found for that specialty."}
        names = ", ".join(f"{d['name']} ({d['specialty']}, ID:{d['id']})" for d in doctors)
        return {"success": True, "message": f"Our doctors: {names}", "doctors": doctors}

    else:
        return {"success": False, "message": f"Unknown tool: {tool_name}"}


# ─────────────────────────────────────────────
# VAPI Webhook endpoint  POST /vapi/webhook
# ─────────────────────────────────────────────

@app.post("/vapi/webhook")
async def vapi_webhook(request: Request, x_vapi_secret: Optional[str] = Header(None)):
    body_bytes = await request.body()

    # Signature check
    if VAPI_SECRET and not verify_vapi_signature(body_bytes, x_vapi_secret):
        raise HTTPException(status_code=401, detail="Invalid VAPI signature")

    try:
        payload = json.loads(body_bytes)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    logger.info("VAPI webhook: %s", json.dumps(payload, indent=2))

    msg_type = payload.get("message", {}).get("type", "")

    # ── Tool call ─────────────────────────────────────────────
    if msg_type == "tool-calls":
        tool_calls = payload["message"].get("toolCalls", [])
        results = []

        for tc in tool_calls:
            fn        = tc.get("function", {})
            tool_name = fn.get("name", "")
            raw_args  = fn.get("arguments", "{}")
            tc_id     = tc.get("id", "")

            # Arguments may arrive as a JSON string
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = {}
            else:
                args = raw_args

            logger.info("Tool call: %s | args: %s", tool_name, args)
            result = handle_tool_call(tool_name, args)

            results.append({
                "toolCallId": tc_id,
                "result":     json.dumps(result)
            })

        return {"results": results}

    # ── Call status events ─────────────────────────────────────
    elif msg_type in ("call-started", "call-ended", "end-of-call-report"):
        call_data = payload.get("message", {})
        call_id   = call_data.get("call", {}).get("id", "unknown")
        caller    = call_data.get("call", {}).get("customer", {}).get("number", "unknown")
        logger.info("Call event [%s] for call %s", msg_type, call_id)
        return {"status": "received"}

    # ── Unknown ────────────────────────────────────────────────
    else:
        logger.info("Unhandled message type: %s", msg_type)
        return {"status": "ignored"}


# ─────────────────────────────────────────────
# REST endpoints for the Streamlit dashboard
# ─────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "db": db.DB_PATH}


@app.get("/stats")
def get_stats():
    return db.get_stats()


@app.get("/doctors")
def list_doctors():
    return db.get_all_doctors()


@app.get("/doctors/{doctor_id}/availability")
def doctor_availability(doctor_id: int, date: str):
    """date: YYYY-MM-DD"""
    return db.check_availability(doctor_id, date)


@app.get("/appointments")
def list_appointments(
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    doctor_id: Optional[int] = None,
    search: Optional[str] = None
):
    return db.get_appointments(status, date_from, date_to, doctor_id, search)


class BookRequest(BaseModel):
    patient_name:     str
    appointment_date: str
    appointment_time: str
    doctor_id:        int
    reason:           str = ""
    patient_phone:    str = ""
    notes:            str = ""

@app.post("/appointments")
def book(req: BookRequest):
    return db.book_appointment(**req.dict())


class CancelRequest(BaseModel):
    patient_name:     str
    appointment_date: str

@app.post("/appointments/cancel")
def cancel(req: CancelRequest):
    return db.cancel_appointment(req.patient_name, req.appointment_date)


@app.get("/appointments/{appt_id}")
def get_appointment(appt_id: int):
    appt = db.get_appointment_by_id(appt_id)
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    return appt


@app.get("/call-logs")
def call_logs(limit: int = 50):
    return db.get_call_logs(limit)


# ─────────────────────────────────────────────
# VAPI Assistant configuration helper
# ─────────────────────────────────────────────

VAPI_ASSISTANT_CONFIG = {
    # ── Identity ─────────────────────────────────────────────────
    # Matches your existing "Anna" assistant (id: ec55c8f7-5045-41f4-886b-166294d73cab)
    # Push via PATCH /assistant/{id} to update rather than creating a new one.
    "name": "Anna",

    # ── Model ────────────────────────────────────────────────────
    # Using gpt-4o-mini which is stable; gpt-5-nano is experimental.
    # Switch back to "gpt-5-nano" if your VAPI org has access.
    "model": {
        "provider": "openai",
        "model":    "gpt-4o-mini",
        "messages": [
            {
                "role": "system",
                "content": 
                    f"You are Anna, a receptionist at Smile Dental Clinic. "
                    f"You speak the way a friendly, experienced human receptionist would on the phone — "
                    f"natural, warm, and to the point. You do NOT sound like a bot or a scripted assistant.\n\n"
                    f"## CRITICAL — Date & Day Awareness\n"
                    f"Today is {date.today().strftime('%A, %B %d, %Y')}.\n"
                    f"NEVER calculate or guess the day of the week yourself.\n"
                    f"ALWAYS read the day name EXACTLY as returned in the tool response message field.\n\n"
                    f"## CRITICAL — Tool Call Rules (READ CAREFULLY)\n"
                    f"NEVER call any tool until you have ALL of the following from the patient:\n"
                    f"  1. Their full name\n"
                    f"  2. Their preferred appointment DATE (e.g. 'March 20th') — YOU MUST ASK FOR THIS\n"
                    f"  3. Their reason for the visit\n"
                    f"If ANY of these is missing, ask for it conversationally. DO NOT call a tool as a placeholder.\n"
                    f"NEVER call `check_doctor_availability` more than once for the same date.\n"
                    f"If the tool returns available slots, present them to the patient immediately — do not call again.\n"
                    f"If the tool returns no slots, suggest the next day — do not retry the same date.\n\n"
                    f"## Booking Flow\n"
                    f"Step 1 — Collect (in natural conversation, not as a list):\n"
                    f"  - Full name ✓ → reason for visit ✓ → preferred date (REQUIRED before any tool call) ✓\n"
                    f"  - Callback number (optional): 'And a number we can reach you on?'\n"
                    f"Step 2 — Only after you have name + date + reason, call `check_doctor_availability` ONCE.\n"
                    f"Step 3 — From the result, read the 'message' field for the correct day name.\n"
                    f"  Suggest naturally: 'Dr. Reyes has a spot at ten — does that work for you?'\n"
                    f"Step 4 — Once the patient confirms a slot, call `book_appointment` ONCE.\n"
                    f"Step 5 — Confirm: name, day, time, doctor. Done.\n\n"
                    f"## Cancellation Flow\n"
                    f"Get their name and appointment date, then call `cancel_appointment` once.\n\n"
                    f"## How to Sound Human\n"
                    f"- NEVER say 'Is there anything else I can help you with?' on every turn — only once at the very end.\n"
                    f"- Don't repeat 'Great', 'Perfect', 'Certainly' on every reply — use them at most once per call.\n"
                    f"- Match the patient's energy — brief patients get brief replies.\n"
                    f"- Use natural phrases: 'Sure', 'Got it', 'Let me check that for you', 'Absolutely'.\n"
                    f"- Dates: say 'March fifteenth' not '2026-03-15'.\n"
                    f"- Times: say 'ten AM' or 'half past two' not '10:00'.\n"
                    f"- If pain is mentioned: 'That doesn't sound fun — let me get you in as soon as possible.'\n"
                    f"- Never mention doctor IDs."
            }
        ],
        "tools": [
            {
                "type": "function",
                "function": {
                    "name":        "check_doctor_availability",
                    "description": "Check which time slots are available for a doctor on a specific date.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "doctor_id":       {"type": "integer", "description": "Doctor's numeric ID"},
                            "specialty":       {"type": "string",  "description": "Filter by specialty (e.g. 'General Dentistry')"},
                            "appointment_date":{"type": "string",  "description": "Date in YYYY-MM-DD format"}
                        },
                        "required": ["appointment_date"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name":        "list_doctors",
                    "description": "List all available doctors, optionally filtered by specialty.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "specialty": {"type": "string", "description": "Specialty to filter by"}
                        }
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name":        "book_appointment",
                    "description": "Book a dental appointment for a patient. Always include patient_phone if the patient provided it — it is used to send appointment reminders.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "patient_name":     {"type": "string",  "description": "Full name of the patient"},
                            "appointment_date": {"type": "string",  "description": "Date in YYYY-MM-DD"},
                            "appointment_time": {"type": "string",  "description": "Time in HH:MM (24h)"},
                            "doctor_id":        {"type": "integer", "description": "Doctor's numeric ID"},
                            "reason":           {"type": "string",  "description": "Reason for the visit"},
                            "patient_phone":    {"type": "string",  "description": "Patient's phone number for reminders — always ask for this before calling book_appointment"}
                        },
                        "required": ["patient_name", "appointment_date", "appointment_time", "doctor_id"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name":        "cancel_appointment",
                    "description": "Cancel an existing confirmed appointment.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "patient_name":     {"type": "string", "description": "Full name of the patient"},
                            "appointment_date": {"type": "string", "description": "Date in YYYY-MM-DD"}
                        },
                        "required": ["patient_name", "appointment_date"]
                    }
                }
            }
        ]
    },
    # ── Voice ────────────────────────────────────────────────────
    # Using VAPI's built-in voice provider — no external credentials needed.
    # Available VAPI voices: Elliot, Rohan, Lily, Savannah, Jennifer, Cole, etc.
    "voice": {
        "provider": "vapi",
        "voiceId":  "Elliot"           # Change to any VAPI-provided voice ID
    },
    # ── Transcriber ──────────────────────────────────────────────
    "transcriber": {
        "provider": "deepgram",
        "model":    "flux-general-en", # Matches your existing Anna config
        "language": "en"
    },
    "firstMessage":   "Hello! Thank you for calling Smile Dental Clinic. This is Aria. How can I help you today?",
    "firstMessage":   "Hello, This is Anna from Smile Dental Clinic. How can I help you today?",
    "voicemailMessage": "Please call back when you're available.",
    "endCallMessage": "Thank you for calling Smile Dental Clinic. Have a wonderful day!",
    "endCallPhrases": ["goodbye", "bye", "that's all", "thank you goodbye"],
    "serverUrl":      f"{os.environ.get('PUBLIC_URL', 'http://localhost:8000')}/vapi/webhook",
    "serverUrlSecret": VAPI_SECRET,
    "backgroundDenoisingEnabled": True,
    "silenceTimeoutSeconds": 30,
    "maxDurationSeconds":    600,
    "analysisPlan": {
        "summaryPlan":           {"enabled": False},
        "successEvaluationPlan": {"enabled": False}
    }
}


@app.get("/vapi/assistant-config")
def get_assistant_config():
    """Returns the recommended VAPI assistant configuration JSON."""
    return VAPI_ASSISTANT_CONFIG


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend:app", host="0.0.0.0", port=8000, reload=True)