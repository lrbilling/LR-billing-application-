import gzip
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont
import qrcode

from app.services.aadhaar_qr_ocr import (
    PhotoExtractionResult,
    extract_multiple_photos,
    extract_single_photo,
)

TEST_FONT_PATH = "/System/Library/Fonts/Supplemental/Arial.ttf"


def _make_dummy_card(lines: list[str], *, size=(960, 480)) -> Image.Image:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    font = (
        ImageFont.truetype(TEST_FONT_PATH, 28)
        if Path(TEST_FONT_PATH).exists()
        else ImageFont.load_default()
    )
    y = 40
    for line in lines:
        draw.text((48, y), line, fill="black", font=font)
        y += 52
    return img


def _make_dummy_v2_secure_qr(
    *,
    name: str = "DUMMY GUEST",
    ref_id: str = "4321202612281900",
    house: str = "7ab",
    street: str = "Annadurai Street",
    location: str = "Main Area",
    vtc: str = "Kanchipuram",
    district: str = "Kanchipuram",
    state: str = "Tamil Nadu",
    pincode: str = "631502",
) -> Image.Image:
    fields = [
        b"V2",
        b"0",
        ref_id.encode("ISO-8859-1"),
        name.encode("ISO-8859-1"),
        b"01-01-1993",
        b"F",
        b"C/O Dummy Parent",
        district.encode("ISO-8859-1"),
        b"",
        house.encode("ISO-8859-1"),
        location.encode("ISO-8859-1"),
        pincode.encode("ISO-8859-1"),
        b"",
        state.encode("ISO-8859-1"),
        street.encode("ISO-8859-1"),
        b"",
        vtc.encode("ISO-8859-1"),
        b"0000",
    ]
    fake_face = b"DUMMY_FACE_PHOTO_BYTES_MUST_NOT_LEAK"
    fake_sig = b"\x01" * 256
    raw = b"\xff".join(fields) + b"\xff" + fake_face + fake_sig
    base10_str = str(int.from_bytes(gzip.compress(raw), "big"))
    return qrcode.make(base10_str).convert("RGB")


def _to_png_bytes(img: Image.Image) -> bytes:
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_single_photo_secure_qr_extracts_only_name_address_last4(tmp_path: Path):
    qr_path = tmp_path / "dummy_qr.png"
    _make_dummy_v2_secure_qr().save(qr_path)

    res = extract_single_photo(qr_path)
    assert res.source == "qr"
    assert res.name == "DUMMY GUEST"
    assert res.name_source == "qr"
    assert res.address is not None and "Annadurai Street" in res.address
    assert res.address_source == "qr"
    assert res.last4 == "4321"
    combined = f"{res.name} {res.address} {res.last4}"
    assert "4321202612281900" not in combined
    assert "DUMMY_FACE" not in combined


def test_single_photo_ocr_letter_to_layout_and_rotated_front(tmp_path: Path):
    letter_path = tmp_path / "dummy_letter.png"
    _make_dummy_card(
        [
            "To",
            "ANITHA SELVAM",
            "14 Temple Street",
            "Kanchipuram Tamil Nadu",
            "PIN Code: 631502",
            "Mobile: 9876543210",
            "1234 5678 9012",
        ]
    ).save(letter_path)

    letter_res = extract_single_photo(letter_path)
    assert letter_res.source == "ocr"
    assert letter_res.name is not None and "ANITHA" in letter_res.name.upper()
    assert letter_res.name_source == "ocr"
    assert letter_res.address is not None and "Temple Street" in letter_res.address
    assert letter_res.address_source == "ocr"
    assert letter_res.last4 == "9012"

    front_path = tmp_path / "dummy_front_rot.png"
    _make_dummy_card(
        [
            "Government of India",
            "KARTHIK RAJAN",
            "DOB: 12/05/1991",
            "Male",
            "2345 6789 4321",
        ]
    ).rotate(90, expand=True).save(front_path)

    front_res = extract_single_photo(front_path)
    assert front_res.source == "ocr"
    assert front_res.name is not None and "KARTHIK" in front_res.name.upper()
    assert front_res.last4 == "4321"
    assert front_res.address is None


def test_qr_overrides_ocr_and_fills_missing_field_from_ocr(tmp_path: Path):
    qr_path = tmp_path / "partial_qr.png"
    _make_dummy_v2_secure_qr(
        name="QR NAME",
        house="",
        street="",
        location="",
        vtc="",
        district="",
        state="",
        pincode="",
    ).save(qr_path)

    with patch(
        "app.services.aadhaar_qr_ocr.ocr_fields",
        return_value={
            "name": "OCR SHOULD NOT OVERRIDE",
            "address": "22 MG Road Chennai 600001",
            "aadhaar_last_4_digit": "8888",
        },
    ):
        res = extract_single_photo(qr_path)
        assert res.source == "qr"
        assert res.name == "QR NAME"
        assert res.name_source == "qr"
        assert res.address == "22 MG Road Chennai 600001"
        assert res.address_source == "ocr"
        assert res.last4 == "4321"


def test_multi_photo_merge_qr_overrides_ocr_and_empty_never_overwrites(tmp_path: Path):
    p1 = tmp_path / "p1.png"
    p2 = tmp_path / "p2.png"
    p3 = tmp_path / "p3.png"
    for p in (p1, p2, p3):
        p.write_bytes(b"stub")

    stub_results = [
        # Photo 1 (OCR): has name + address + last4
        PhotoExtractionResult(
            name="DUMMY GUEST",
            address="14 Temple Street, Kanchipuram 631502",
            gender="female",
            last4="4321",
            source="ocr",
            name_source="ocr",
            address_source="ocr",
            gender_source="ocr",
        ),
        # Photo 2 (QR): overrides name only; empty address must NOT overwrite OCR address!
        PhotoExtractionResult(
            name="Dummy Guest",
            address=None,
            gender=None,
            last4="4321",
            source="qr",
            name_source="qr",
            address_source=None,
            gender_source=None,
        ),
        # Photo 3 (empty): must NOT overwrite anything
        PhotoExtractionResult(
            name=None,
            address=None,
            gender=None,
            last4=None,
            source="none",
            name_source=None,
            address_source=None,
            gender_source=None,
        ),
    ]

    with patch("app.services.aadhaar_qr_ocr.extract_single_photo", side_effect=stub_results):
        merged = extract_multiple_photos([p1, p2, p3])
        assert merged.merged is True
        assert merged.conflict is False
        assert merged.source == "qr"
        assert merged.name == "Dummy Guest"
        assert merged.name_source == "qr"
        assert merged.address == "14 Temple Street, Kanchipuram 631502"
        assert merged.address_source == "ocr"
        assert merged.last4 == "4321"


def test_multi_photo_name_conflict_does_not_merge(tmp_path: Path):
    p1 = tmp_path / "a.png"
    p2 = tmp_path / "b.png"
    p1.write_bytes(b"stub")
    p2.write_bytes(b"stub")

    stub_results = [
        PhotoExtractionResult("ALICE KUMAR", "Addr 1", "female", "1111", "qr", "qr", "qr", "qr"),
        PhotoExtractionResult("BOB KUMAR", "Addr 2", "male", "1111", "ocr", "ocr", "ocr", "ocr"),
    ]
    with patch("app.services.aadhaar_qr_ocr.extract_single_photo", side_effect=stub_results):
        res = extract_multiple_photos([p1, p2])
        assert res.merged is False
        assert res.conflict is True
        assert res.name is None
        assert res.address is None
        assert res.last4 is None
        assert "different cards" in (res.conflict_reason or "").lower()


def test_multi_photo_last4_conflict_does_not_merge(tmp_path: Path):
    p1 = tmp_path / "a.png"
    p2 = tmp_path / "b.png"
    p1.write_bytes(b"stub")
    p2.write_bytes(b"stub")

    stub_results = [
        PhotoExtractionResult("SAME NAME", "Addr 1", "male", "1111", "qr", "qr", "qr", "qr"),
        PhotoExtractionResult("SAME NAME", "Addr 1", "male", "9999", "ocr", "ocr", "ocr", "ocr"),
    ]
    with patch("app.services.aadhaar_qr_ocr.extract_single_photo", side_effect=stub_results):
        res = extract_multiple_photos([p1, p2])
        assert res.merged is False
        assert res.conflict is True
        assert res.name is None
        assert res.address is None
        assert "last 4" in (res.conflict_reason or "").lower()
        assert "different cards" in (res.conflict_reason or "").lower()


def test_milestone2_api_multi_upload_validation_cleanup_and_privacy(
    anon_client: TestClient,
    client: TestClient,
    staff_client: TestClient,
):
    dummy_png = _to_png_bytes(_make_dummy_card(["Test"]))
    files = [
        ("files", ("front.png", dummy_png, "image/png")),
        ("files", ("back.png", dummy_png, "image/png")),
    ]

    # Auth required (401)
    assert anon_client.post("/api/id-autofill", files=files, data={"consent": "true"}).status_code == 401
    # Consent required (400)
    assert staff_client.post("/api/id-autofill", files=files, data={"consent": "false"}).status_code == 400
    # At least one file required (400)
    assert staff_client.post("/api/id-autofill", data={"consent": "true"}).status_code == 400
    # Only JPG/PNG allowed (400)
    assert (
        staff_client.post(
            "/api/id-autofill",
            files=[("files", ("card.webp", dummy_png, "image/webp"))],
            data={"consent": "true"},
        ).status_code
        == 400
    )

    seen_paths: list[Path] = []

    def fake_ok(paths: list[Path]):
        seen_paths.extend(paths)
        from app.services.aadhaar_qr_ocr import MergedExtractionResult

        return MergedExtractionResult(
            name="DUMMY GUEST",
            address="7ab Annadurai Street, Kanchipuram 631502",
            gender="female",
            last4="4321",
            source="qr",
            name_source="qr",
            address_source="ocr",
            gender_source="qr",
            conflict=False,
            conflict_reason=None,
            merged=True,
        )

    def fake_fail(paths: list[Path]):
        seen_paths.extend(paths)
        raise RuntimeError("Simulated crash")

    with patch("app.routers.id_autofill.extract_multiple_photos", side_effect=fake_ok):
        res = staff_client.post("/api/id-autofill", files=files, data={"consent": "true"})
        assert res.status_code == 200
        body = res.json()
        assert set(body.keys()) == {
            "name",
            "address",
            "gender",
            "last4",
            "source",
            "fieldSources",
            "conflict",
            "conflictReason",
            "merged",
        }
        assert body["fieldSources"] == {"name": "qr", "address": "ocr", "gender": "qr"}
        assert body["gender"] == "female"
        assert "verified" not in str(body).lower()
    assert len(seen_paths) == 2
    assert all(not p.exists() for p in seen_paths)

    with patch("app.routers.id_autofill.extract_multiple_photos", side_effect=fake_fail):
        err = staff_client.post("/api/id-autofill", files=files, data={"consent": "true"})
        assert err.status_code == 422
    assert len(seen_paths) == 4
    assert all(not p.exists() for p in seen_paths)

    logs = client.get("/api/audit-logs").json()
    id_logs = [entry for entry in logs if entry["action"] == "id_autofill.scanned"]
    assert len(id_logs) == 1
    serialized = str(id_logs[0]).lower()
    assert "dummy guest" not in serialized
    assert "annadurai" not in serialized
    assert "4321" not in serialized
    assert id_logs[0]["details"]["photoCount"] == 2
