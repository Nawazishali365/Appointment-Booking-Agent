"""
database.py — Dental Clinic Appointment Manager
SQLite database layer: doctors, availability, appointments
"""

import sqlite3
import json
from datetime import datetime, date, time, timedelta
from contextlib import contextmanager
from typing import Optional
import os

DB_PATH = os.environ.get("DB_PATH", "dental_clinic.db")

# ─────────────────────────────────────────────
# Connection helpers
# ─────────────────────────────────────────────

@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ─────────────────────────────────────────────
# Schema creation
# ─────────────────────────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS doctors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    specialty   TEXT    NOT NULL,
    email       TEXT    UNIQUE NOT NULL,
    phone       TEXT,
    created_at  TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS doctor_schedule (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    doctor_id   INTEGER NOT NULL REFERENCES doctors(id) ON DELETE CASCADE,
    day_of_week INTEGER NOT NULL CHECK(day_of_week BETWEEN 0 AND 6),  -- 0=Mon, 6=Sun
    start_time  TEXT    NOT NULL,   -- "HH:MM"
    end_time    TEXT    NOT NULL,
    slot_minutes INTEGER DEFAULT 30,
    UNIQUE(doctor_id, day_of_week)
);

CREATE TABLE IF NOT EXISTS appointments (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_name    TEXT    NOT NULL,
    patient_phone   TEXT,
    doctor_id       INTEGER NOT NULL REFERENCES doctors(id),
    appointment_date TEXT   NOT NULL,   -- "YYYY-MM-DD"
    appointment_time TEXT   NOT NULL,   -- "HH:MM"
    reason          TEXT,
    status          TEXT    DEFAULT 'confirmed'
                            CHECK(status IN ('confirmed','cancelled','completed','no_show')),
    notes           TEXT,
    created_at      TEXT    DEFAULT (datetime('now')),
    updated_at      TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS call_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    vapi_call_id    TEXT    UNIQUE,
    caller_number   TEXT,
    action          TEXT,   -- 'book' | 'cancel' | 'inquiry'
    outcome         TEXT,
    appointment_id  INTEGER REFERENCES appointments(id),
    raw_payload     TEXT,
    created_at      TEXT    DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_appts_date     ON appointments(appointment_date);
CREATE INDEX IF NOT EXISTS idx_appts_doctor   ON appointments(doctor_id);
CREATE INDEX IF NOT EXISTS idx_appts_patient  ON appointments(patient_name);
CREATE INDEX IF NOT EXISTS idx_appts_status   ON appointments(status);
"""


def init_db():
    """Create tables and seed demo data if first run."""
    with get_connection() as conn:
        conn.executescript(SCHEMA)

    # Seed demo doctors only when table is empty
    with get_connection() as conn:
        if conn.execute("SELECT COUNT(*) FROM doctors").fetchone()[0] == 0:
            _seed_demo_data(conn)


def _seed_demo_data(conn: sqlite3.Connection):
    doctors = [
        ("Dr. Sarah Mitchell",  "General Dentistry",   "s.mitchell@smileclinic.com",  "+1-555-0101"),
        ("Dr. James Harlow",    "Orthodontics",        "j.harlow@smileclinic.com",    "+1-555-0102"),
        ("Dr. Priya Nair",      "Oral Surgery",        "p.nair@smileclinic.com",      "+1-555-0103"),
        ("Dr. Carlos Reyes",    "Pediatric Dentistry", "c.reyes@smileclinic.com",     "+1-555-0104"),
    ]
    conn.executemany(
        "INSERT INTO doctors (name, specialty, email, phone) VALUES (?,?,?,?)",
        doctors
    )

    # Working Mon–Fri, two slot sizes
    doctor_ids = [r[0] for r in conn.execute("SELECT id FROM doctors").fetchall()]
    schedules = []
    for doc_id in doctor_ids:
        for dow in range(5):          # Monday–Friday
            schedules.append((doc_id, dow, "09:00", "17:00", 30))
    conn.executemany(
        "INSERT INTO doctor_schedule (doctor_id, day_of_week, start_time, end_time, slot_minutes) VALUES (?,?,?,?,?)",
        schedules
    )

    # A few sample appointments
    today = date.today()
    sample_appts = [
        ("Alice Johnson",   None, doctor_ids[0], str(today + timedelta(days=1)), "10:00", "Routine checkup",  "confirmed"),
        ("Bob Martinez",    None, doctor_ids[1], str(today + timedelta(days=2)), "14:00", "Braces adjustment", "confirmed"),
        ("Carol White",     None, doctor_ids[2], str(today + timedelta(days=3)), "11:30", "Wisdom tooth pain", "confirmed"),
        ("David Lee",       None, doctor_ids[0], str(today - timedelta(days=2)), "09:00", "Cleaning",          "completed"),
    ]
    conn.executemany(
        """INSERT INTO appointments
           (patient_name, patient_phone, doctor_id, appointment_date, appointment_time, reason, status)
           VALUES (?,?,?,?,?,?,?)""",
        sample_appts
    )


# ─────────────────────────────────────────────
# Doctor helpers
# ─────────────────────────────────────────────

def get_all_doctors() -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM doctors ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def get_doctor(doctor_id: int) -> Optional[dict]:
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM doctors WHERE id=?", (doctor_id,)).fetchone()
        return dict(r) if r else None


# ─────────────────────────────────────────────
# Availability helpers
# ─────────────────────────────────────────────

def _time_slots(start: str, end: str, minutes: int) -> list[str]:
    fmt = "%H:%M"
    current = datetime.strptime(start, fmt)
    finish  = datetime.strptime(end,   fmt)
    slots   = []
    while current + timedelta(minutes=minutes) <= finish:
        slots.append(current.strftime(fmt))
        current += timedelta(minutes=minutes)
    return slots


def check_availability(doctor_id: int, appt_date: str) -> dict:
    """
    Returns {'available': bool, 'slots': [...], 'doctor': {...}, 'message': str}
    appt_date: "YYYY-MM-DD"
    """
    try:
        d = datetime.strptime(appt_date, "%Y-%m-%d").date()
    except ValueError:
        return {"available": False, "slots": [], "message": "Invalid date format. Use YYYY-MM-DD."}

    if d < date.today():
        return {"available": False, "slots": [], "message": "Cannot book appointments in the past."}

    dow = d.weekday()   # 0=Mon

    with get_connection() as conn:
        doctor = conn.execute("SELECT * FROM doctors WHERE id=?", (doctor_id,)).fetchone()
        if not doctor:
            return {"available": False, "slots": [], "message": "Doctor not found."}

        schedule = conn.execute(
            "SELECT * FROM doctor_schedule WHERE doctor_id=? AND day_of_week=?",
            (doctor_id, dow)
        ).fetchone()

        if not schedule:
            return {
                "available": False, "slots": [],
                "doctor": dict(doctor),
                "message": f"{doctor['name']} does not work on {d.strftime('%A')}s."
            }

        all_slots = _time_slots(schedule["start_time"], schedule["end_time"], schedule["slot_minutes"])

        booked = {
            r[0] for r in conn.execute(
                "SELECT appointment_time FROM appointments "
                "WHERE doctor_id=? AND appointment_date=? AND status='confirmed'",
                (doctor_id, appt_date)
            ).fetchall()
        }

        free_slots = [s for s in all_slots if s not in booked]

    return {
        "available": bool(free_slots),
        "slots":     free_slots,
        "booked":    list(booked),
        "doctor":    dict(doctor),
        "date":      appt_date,
        "day_of_week": d.strftime("%A"),   # e.g. "Friday" — model MUST use this exact value
        "message":   (
            f"{doctor['name']} has {len(free_slots)} open slot(s) on "
            f"{d.strftime('%A')}, {d.strftime('%B %d, %Y')}."   # e.g. "Friday, March 13, 2026"
            if free_slots
            else f"{doctor['name']} is fully booked on "
                 f"{d.strftime('%A')}, {d.strftime('%B %d, %Y')}."
        )
    }


def check_availability_by_specialty(specialty: str, appt_date: str) -> list[dict]:
    """Check all doctors of a given specialty for a date."""
    with get_connection() as conn:
        doctors = conn.execute(
            "SELECT id FROM doctors WHERE LOWER(specialty) LIKE ?",
            (f"%{specialty.lower()}%",)
        ).fetchall()
    return [check_availability(r[0], appt_date) for r in doctors]


# ─────────────────────────────────────────────
# Appointment CRUD
# ─────────────────────────────────────────────

def book_appointment(
    patient_name: str,
    appointment_date: str,
    appointment_time: str,
    doctor_id: int,
    reason: str = "",
    patient_phone: str = "",
    notes: str = ""
) -> dict:
    """Returns {'success': bool, 'appointment_id': int|None, 'message': str}"""

    # Validate slot
    avail = check_availability(doctor_id, appointment_date)
    if not avail["available"]:
        return {"success": False, "appointment_id": None, "message": avail["message"]}

    if appointment_time not in avail["slots"]:
        taken = appointment_time in avail.get("booked", [])
        return {
            "success": False, "appointment_id": None,
            "message": (
                f"Slot {appointment_time} is already booked."
                if taken
                else f"Slot {appointment_time} is not a valid time slot. Available: {', '.join(avail['slots'][:5])}..."
            )
        }

    with get_connection() as conn:
        cur = conn.execute(
            """INSERT INTO appointments
               (patient_name, patient_phone, doctor_id, appointment_date, appointment_time, reason, notes)
               VALUES (?,?,?,?,?,?,?)""",
            (patient_name.strip(), patient_phone, doctor_id,
             appointment_date, appointment_time, reason.strip(), notes)
        )
        appt_id = cur.lastrowid
        doctor  = dict(conn.execute("SELECT * FROM doctors WHERE id=?", (doctor_id,)).fetchone())

    d = datetime.strptime(appointment_date, "%Y-%m-%d")
    return {
        "success": True,
        "appointment_id": appt_id,
        "message": (
            f"✅ Appointment confirmed! {patient_name}, you're booked with "
            f"{doctor['name']} on {d.strftime('%A, %B %d %Y')} at {appointment_time}. "
            f"Reason: {reason or 'Not specified'}."
        ),
        "appointment": {
            "id": appt_id,
            "patient_name": patient_name,
            "doctor": doctor["name"],
            "date": appointment_date,
            "time": appointment_time,
            "reason": reason,
        }
    }


def cancel_appointment(patient_name: str, appointment_date: str) -> dict:
    """Cancel by patient name + date. Returns {'success': bool, 'message': str}"""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT a.*, d.name as doctor_name
               FROM appointments a JOIN doctors d ON a.doctor_id=d.id
               WHERE LOWER(a.patient_name)=LOWER(?) AND a.appointment_date=?
               AND a.status='confirmed'""",
            (patient_name.strip(), appointment_date)
        ).fetchall()

        if not rows:
            return {
                "success": False,
                "message": f"No confirmed appointment found for {patient_name} on {appointment_date}."
            }

        if len(rows) > 1:
            details = "; ".join(f"{r['appointment_time']} with {r['doctor_name']}" for r in rows)
            return {
                "success": False,
                "message": f"Multiple appointments found: {details}. Please call us directly to cancel a specific one.",
                "appointments": [dict(r) for r in rows]
            }

        appt = rows[0]
        conn.execute(
            "UPDATE appointments SET status='cancelled', updated_at=datetime('now') WHERE id=?",
            (appt["id"],)
        )

    d = datetime.strptime(appointment_date, "%Y-%m-%d")
    return {
        "success": True,
        "message": (
            f"❌ Appointment cancelled. {patient_name}'s appointment with {appt['doctor_name']} "
            f"on {d.strftime('%A, %B %d %Y')} at {appt['appointment_time']} has been cancelled."
        ),
        "appointment_id": appt["id"]
    }


def get_appointments(
    status: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    doctor_id: Optional[int] = None,
    search: Optional[str] = None
) -> list[dict]:
    query = """
        SELECT a.*, d.name as doctor_name, d.specialty as doctor_specialty
        FROM appointments a JOIN doctors d ON a.doctor_id=d.id
        WHERE 1=1
    """
    params = []
    if status:
        query += " AND a.status=?"
        params.append(status)
    if date_from:
        query += " AND a.appointment_date >= ?"
        params.append(date_from)
    if date_to:
        query += " AND a.appointment_date <= ?"
        params.append(date_to)
    if doctor_id:
        query += " AND a.doctor_id=?"
        params.append(doctor_id)
    if search:
        query += " AND (LOWER(a.patient_name) LIKE ? OR LOWER(a.reason) LIKE ?)"
        params += [f"%{search.lower()}%", f"%{search.lower()}%"]

    query += " ORDER BY a.appointment_date, a.appointment_time"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_appointment_by_id(appt_id: int) -> Optional[dict]:
    with get_connection() as conn:
        r = conn.execute(
            """SELECT a.*, d.name as doctor_name, d.specialty
               FROM appointments a JOIN doctors d ON a.doctor_id=d.id
               WHERE a.id=?""",
            (appt_id,)
        ).fetchone()
        return dict(r) if r else None


def get_stats() -> dict:
    with get_connection() as conn:
        today = str(date.today())
        total        = conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
        confirmed    = conn.execute("SELECT COUNT(*) FROM appointments WHERE status='confirmed'").fetchone()[0]
        cancelled    = conn.execute("SELECT COUNT(*) FROM appointments WHERE status='cancelled'").fetchone()[0]
        completed    = conn.execute("SELECT COUNT(*) FROM appointments WHERE status='completed'").fetchone()[0]
        today_appts  = conn.execute(
            "SELECT COUNT(*) FROM appointments WHERE appointment_date=? AND status='confirmed'", (today,)
        ).fetchone()[0]
        total_doctors = conn.execute("SELECT COUNT(*) FROM doctors").fetchone()[0]
        return {
            "total": total, "confirmed": confirmed, "cancelled": cancelled,
            "completed": completed, "today": today_appts, "doctors": total_doctors
        }


# ─────────────────────────────────────────────
# Call log
# ─────────────────────────────────────────────

def log_call(vapi_call_id: str, caller_number: str, action: str,
             outcome: str, appointment_id: Optional[int], raw_payload: dict) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO call_logs
               (vapi_call_id, caller_number, action, outcome, appointment_id, raw_payload)
               VALUES (?,?,?,?,?,?)""",
            (vapi_call_id, caller_number, action, outcome, appointment_id, json.dumps(raw_payload))
        )
        return cur.lastrowid


def get_call_logs(limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM call_logs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


if __name__ == "__main__":
    init_db()
    print("✅ Database initialized.")
    print("Doctors:", [d["name"] for d in get_all_doctors()])
    avail = check_availability(1, str(date.today() + timedelta(days=1)))
    print("Availability sample:", avail["message"], "| Free slots:", avail["slots"][:4])