"""
Real hotel room inventory seed (idempotent).

16 rooms across 3 floors using ONLY two room types:
- Ground floor (4): 1001, 1002, 1003, 1004 (all 2 Bedroom)
- First floor  (6): 1101 (3 Bedroom); 1102, 1103, 1104, 1105, 1106 (2 Bedroom)
- Second floor (6): 1201 (3 Bedroom); 1202, 1203, 1204, 1205, 1206 (2 Bedroom)

Standard GST-inclusive nightly base prices (editable anytime by Admin):
- 2 Bedroom: ₹2,000 (200000 paise)
- 3 Bedroom: ₹2,700 (270000 paise)

Running `seed_real_rooms` again NEVER creates duplicates and NEVER overwrites edited prices.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Room

FLOOR_ORDER = ["Ground floor", "First floor", "Second floor"]
REAL_ROOM_TYPES = ["2 Bedroom", "3 Bedroom"]

BASE_PRICE_PAISE_BY_TYPE: dict[str, int] = {
    "2 Bedroom": 200000,  # ₹2,000 / night (GST-inclusive)
    "3 Bedroom": 270000,  # ₹2,700 / night (GST-inclusive)
}

REAL_ROOMS: list[dict[str, str]] = [
    # Ground floor (4) — all 2 Bedroom
    {"id": "room-1001", "number": "1001", "type": "2 Bedroom", "floor": "Ground floor"},
    {"id": "room-1002", "number": "1002", "type": "2 Bedroom", "floor": "Ground floor"},
    {"id": "room-1003", "number": "1003", "type": "2 Bedroom", "floor": "Ground floor"},
    {"id": "room-1004", "number": "1004", "type": "2 Bedroom", "floor": "Ground floor"},
    # First floor (6) — 1101 is 3 Bedroom; 1102-1106 are 2 Bedroom
    {"id": "room-1101", "number": "1101", "type": "3 Bedroom", "floor": "First floor"},
    {"id": "room-1102", "number": "1102", "type": "2 Bedroom", "floor": "First floor"},
    {"id": "room-1103", "number": "1103", "type": "2 Bedroom", "floor": "First floor"},
    {"id": "room-1104", "number": "1104", "type": "2 Bedroom", "floor": "First floor"},
    {"id": "room-1105", "number": "1105", "type": "2 Bedroom", "floor": "First floor"},
    {"id": "room-1106", "number": "1106", "type": "2 Bedroom", "floor": "First floor"},
    # Second floor (6) — 1201 is 3 Bedroom; 1202-1206 are 2 Bedroom
    {"id": "room-1201", "number": "1201", "type": "3 Bedroom", "floor": "Second floor"},
    {"id": "room-1202", "number": "1202", "type": "2 Bedroom", "floor": "Second floor"},
    {"id": "room-1203", "number": "1203", "type": "2 Bedroom", "floor": "Second floor"},
    {"id": "room-1204", "number": "1204", "type": "2 Bedroom", "floor": "Second floor"},
    {"id": "room-1205", "number": "1205", "type": "2 Bedroom", "floor": "Second floor"},
    {"id": "room-1206", "number": "1206", "type": "2 Bedroom", "floor": "Second floor"},
]


def room_floor_sort_key(room: Room) -> tuple[int, str, int, str]:
    floor_name = (room.floor or "").strip()
    idx = FLOOR_ORDER.index(floor_name) if floor_name in FLOOR_ORDER else len(FLOOR_ORDER)
    digits = "".join(ch for ch in room.number if ch.isdigit())
    return (idx, floor_name.lower(), int(digits) if digits else 0, room.number.lower())


def seed_real_rooms(db: Session) -> int:
    """
    Inserts any missing real rooms. Never creates duplicates and never overwrites
    existing rooms (so Admin-edited prices and notes are preserved).
    Returns count of rooms inserted.
    """
    existing_numbers = {
        str(num).strip().lower()
        for num in db.execute(select(Room.number)).scalars().all()
    }
    inserted = 0
    for spec in REAL_ROOMS:
        if spec["number"].lower() in existing_numbers:
            continue
        db.add(
            Room(
                id=spec["id"],
                number=spec["number"],
                type=spec["type"],
                floor=spec["floor"],
                price_per_night_paise=BASE_PRICE_PAISE_BY_TYPE[spec["type"]],
                notes=None,
            )
        )
        existing_numbers.add(spec["number"].lower())
        inserted += 1
    if inserted > 0:
        db.commit()
    return inserted
