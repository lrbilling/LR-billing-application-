"""
Backend module wrapping the user's working `test_qr.py` prototype:
- Layer 1: Secure QR reading (`zxing-cpp` + `pyaadhaar.decode.AadhaarSecureQr`)
- Layer 2: `RapidOCR` fallback (`ocr_fields` / `read_card` logic kept verbatim)

Runs 100% locally on CPU with no cloud APIs.

PRIVACY GUARANTEES:
- Never saves or logs uploaded photos, full Aadhaar numbers, VIDs, raw QR text,
  raw OCR text, or embedded face photo bytes.
- Keeps at most `name`, `address`, and `last4` (4 digits only, used for conflict
  checks across multiple photos in Milestone 2).
- Never labels results "verified": the QR cryptographic signature is not checked.
"""

from dataclasses import dataclass
from pathlib import Path
import re
import sys
import types
from typing import Literal, Optional

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from rapidocr_onnxruntime import RapidOCR
import zxingcpp

FieldSource = Optional[Literal["qr", "ocr"]]
ExtractionSource = Literal["qr", "ocr", "none"]
NormalizedGender = Optional[Literal["male", "female", "other"]]


def _normalize_gender(value: object) -> NormalizedGender:
    if not value:
        return None
    low = str(value).strip().lower()
    if low in {"m", "male"}:
        return "male"
    if low in {"f", "female"}:
        return "female"
    if low in {"t", "o", "other", "transgender"}:
        return "other"
    return None

_FULL_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_VID_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_LAST4_RE = re.compile(r"^\d{4}$")

_ocr_engine: Optional[RapidOCR] = None


def _get_engine() -> RapidOCR:
    global _ocr_engine
    if _ocr_engine is None:
        _ocr_engine = RapidOCR()
    return _ocr_engine


def _import_aadhaar_secure_qr():
    """
    Imports `AadhaarSecureQr` from `pyaadhaar` without requiring the native `libzbar`
    shared library, since QR reading is handled strictly by `zxing-cpp`.
    """
    try:
        from pyaadhaar.decode import AadhaarSecureQr

        return AadhaarSecureQr
    except ImportError:
        if "pyzbar.pyzbar" not in sys.modules:
            pkg = types.ModuleType("pyzbar")
            sub = types.ModuleType("pyzbar.pyzbar")
            sub.decode = lambda *_args, **_kwargs: []  # type: ignore[attr-defined]
            pkg.pyzbar = sub  # type: ignore[attr-defined]
            sys.modules["pyzbar"] = pkg
            sys.modules["pyzbar.pyzbar"] = sub
        from pyaadhaar.decode import AadhaarSecureQr

        return AadhaarSecureQr


# --- Logic from test_qr.py (preserved verbatim) ---

def find_secure_qr(img: Image.Image) -> Optional[str]:
    for scale in (1, 2, 3):
        big = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
        sharp = big.filter(ImageFilter.UnsharpMask(2, 200, 0))
        for version in (big, sharp):
            padded = ImageOps.expand(version, 40, 255)
            for mode in (zxingcpp.Binarizer.LocalAverage, zxingcpp.Binarizer.GlobalHistogram):
                for r in zxingcpp.read_barcodes(
                    padded,
                    formats=zxingcpp.BarcodeFormat.QRCode,
                    binarizer=mode,
                ):
                    if r.text.isdigit():
                        return r.text
    return None


def ocr_fields(img: Image.Image) -> dict[str, str]:
    # Try each rotation; keep the first one where the card reads properly
    best: dict[str, str] = {}
    for angle in (0, 90, 270, 180):
        data = read_card(img.rotate(angle, expand=True))
        if sum(map(bool, data.values())) > sum(map(bool, best.values())):
            best = data
        if (best.get("name") and best.get("dob")) or best.get("address"):
            break
    return best


def read_card(img: Image.Image) -> dict[str, str]:
    engine = _get_engine()
    big = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    result, _ = engine(np.array(big.convert("RGB")))
    lines = [item[1].strip() for item in (result or [])]
    full = "\n".join(lines)
    data: dict[str, str] = {}

    try:
        # Address block: starts after "To", ends at the PIN code
        start = next((i for i, t in enumerate(lines) if t.lower() == "to"), None)
        if start is not None:
            block = []
            for t in lines[start + 1:]:
                if re.search(r"mobile", t, re.I):
                    break
                if re.search(r"[A-Za-z]{2}", t):
                    block.append(t)
                if re.search(r"PIN", t, re.I):
                    break
            if block:
                data["name"] = block[0]
                data["address"] = " ".join(block[1:])

        # Card front has no "To": the name is the English line just above DOB
        if not data.get("name"):
            for i, t in enumerate(lines):
                if re.search(r"DOB|D0B|Year of Birth", t, re.I):
                    for prev in reversed(lines[:i]):
                        if (
                            re.fullmatch(r"[A-Za-z][A-Za-z .]{2,}", prev)
                            and not re.search(r"government|india|issue", prev, re.I)
                        ):
                            data["name"] = prev
                            break
                    break

        # Card back: the address sits between "Address" and the 6-digit PIN
        if not data.get("address"):
            start = next((i for i, t in enumerate(lines) if re.match(r"Address", t, re.I)), None)
            if start is not None:
                block = []
                for t in lines[start:]:
                    if re.search(r"[A-Za-z0-9]{2}", t):
                        block.append(t)
                    pin = re.search(r"(?<!\d)(\d{6})(?!\d)", t)
                    if pin:
                        data["pincode"] = pin.group(1)
                        break
                text_block = " ".join(block)
                data["address"] = re.sub(r"^Address\s*:?\s*", "", text_block, flags=re.I)

        patterns = {
            "dob": r"D[O0]B\D{0,3}(\d{2}/?\d{2}/?\d{4})",
            "pincode": r"PIN\s*Code\D{0,3}(\d{6})",
            "gender": r"\b(Female|Male|FEMALE|MALE)\b",
            "aadhaar_last_4_digit": r"(?<!\d)(?<!\d )\d{4} ?\d{4} ?(\d{4})(?! ?\d)",
        }
        for key, pattern in patterns.items():
            m = re.search(pattern, full)
            data[key] = m.group(1) if m else data.get(key, "")
        return data
    finally:
        # Drop references to raw OCR text promptly; never log or persist them.
        lines.clear()
        del full


# --- Privacy-safe wrapper returning only name, address, last4, and sources ---

@dataclass(frozen=True)
class PhotoExtractionResult:
    name: Optional[str]
    address: Optional[str]
    gender: NormalizedGender
    last4: Optional[str]
    source: ExtractionSource
    name_source: FieldSource
    address_source: FieldSource
    gender_source: FieldSource


def _clean_text(value: object) -> Optional[str]:
    if not value:
        return None
    text = str(value)
    text = _VID_RE.sub("", text)
    text = _FULL_AADHAAR_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,:-;")
    return text or None


def _clean_last4(value: object) -> Optional[str]:
    if not value:
        return None
    candidate = str(value).strip()
    if _LAST4_RE.match(candidate):
        return candidate
    digits = re.sub(r"\D", "", candidate)
    return digits[-4:] if len(digits) == 4 else None


def _compose_qr_address(decoded: dict) -> Optional[str]:
    keys = ("house", "street", "location", "vtc", "district", "state", "pincode")
    parts: list[str] = []
    seen: set[str] = set()
    for key in keys:
        cleaned = _clean_text(decoded.get(key))
        if not cleaned:
            continue
        low = cleaned.lower()
        if low in seen:
            continue
        seen.add(low)
        parts.append(cleaned)
    return ", ".join(parts) if parts else None


def extract_single_photo(image_path: Path) -> PhotoExtractionResult:
    """
    Runs `test_qr.py` logic on one local temporary image:
    1. Try Secure QR (`zxing-cpp` + `pyaadhaar`).
    2. If QR fails or `name` or `address` is missing, run RapidOCR fallback.
    3. QR overrides OCR; empty values never overwrite filled ones.
    4. Returns ONLY `name`, `address`, `last4` (max 4 digits), and source metadata.
    """
    with Image.open(image_path) as raw:
        img = ImageOps.exif_transpose(raw).convert("L")

    name: Optional[str] = None
    address: Optional[str] = None
    gender: NormalizedGender = None
    last4: Optional[str] = None
    name_source: FieldSource = None
    address_source: FieldSource = None
    gender_source: FieldSource = None
    qr_used = False
    ocr_used = False

    # 1. Try Secure QR first
    qr_text = find_secure_qr(img)
    if qr_text:
        decoded: dict = {}
        try:
            AadhaarSecureQr = _import_aadhaar_secure_qr()
            decoded = AadhaarSecureQr(int(qr_text)).decodeddata() or {}
            qr_name = _clean_text(decoded.get("name"))
            qr_address = _compose_qr_address(decoded)
            qr_gender = _normalize_gender(decoded.get("gender"))
            qr_last4 = _clean_last4(decoded.get("aadhaar_last_4_digit"))

            if qr_name:
                name = qr_name[:160]
                name_source = "qr"
                qr_used = True
            if qr_address:
                address = qr_address[:500]
                address_source = "qr"
                qr_used = True
            if qr_gender:
                gender = qr_gender
                gender_source = "qr"
                qr_used = True
            if qr_last4:
                last4 = qr_last4
        except Exception:
            # Secure QR decode failed -> fall back cleanly to OCR
            pass
        finally:
            # Discard raw QR payload, reference ID, photo bytes, DOB immediately
            decoded.clear()
            del qr_text

    # 2. Run OCR if QR failed OR name, address, or gender is still missing
    if not name or not address or not gender:
        ocr_data: dict[str, str] = {}
        try:
            ocr_data = ocr_fields(img)
            ocr_name = _clean_text(ocr_data.get("name"))
            ocr_address = _clean_text(ocr_data.get("address"))
            ocr_gender = _normalize_gender(ocr_data.get("gender"))
            ocr_last4 = _clean_last4(ocr_data.get("aadhaar_last_4_digit"))

            # QR overrides OCR; empty values never overwrite filled ones
            if not name and ocr_name:
                name = ocr_name[:160]
                name_source = "ocr"
                ocr_used = True
            if not address and ocr_address:
                address = ocr_address[:500]
                address_source = "ocr"
                ocr_used = True
            if not gender and ocr_gender:
                gender = ocr_gender
                gender_source = "ocr"
                ocr_used = True
            if not last4 and ocr_last4:
                last4 = ocr_last4
        finally:
            ocr_data.clear()

    if qr_used:
        source: ExtractionSource = "qr"
    elif ocr_used:
        source = "ocr"
    else:
        source = "none"

    return PhotoExtractionResult(
        name=name,
        address=address,
        gender=gender,
        last4=last4,
        source=source,
        name_source=name_source,
        address_source=address_source,
        gender_source=gender_source,
    )


@dataclass(frozen=True)
class MergedExtractionResult:
    name: Optional[str]
    address: Optional[str]
    gender: NormalizedGender
    last4: Optional[str]
    source: ExtractionSource
    name_source: FieldSource
    address_source: FieldSource
    gender_source: FieldSource
    conflict: bool = False
    conflict_reason: Optional[str] = None
    merged: bool = True


def _normalize_name_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def extract_multiple_photos(image_paths: list[Path]) -> MergedExtractionResult:
    """
    Multi-photo extraction & safe merge.
    - For each photo, calls `extract_single_photo()` (QR first, OCR fallback when missing/failed).
    - If names OR last 4 digits conflict across photos, warns they may be different cards
      and does NOT merge.
    - Otherwise merges with QR overriding OCR, and empty values never overwriting filled ones.
    """
    if not image_paths:
        return MergedExtractionResult(
            name=None,
            address=None,
            gender=None,
            last4=None,
            source="none",
            name_source=None,
            address_source=None,
            gender_source=None,
        )

    per_photo: list[PhotoExtractionResult] = [extract_single_photo(path) for path in image_paths]

    name_keys = {_normalize_name_key(r.name) for r in per_photo if r.name}
    last4_vals = {r.last4 for r in per_photo if r.last4}

    conflict_parts: list[str] = []
    if len(name_keys) > 1:
        conflict_parts.append("different names")
    if len(last4_vals) > 1:
        conflict_parts.append("different last 4 digits")

    if conflict_parts:
        reason = (
            f"Photos show {' and '.join(conflict_parts)} — they may be different cards. "
            "Results were not merged. Please upload photos of one card or enter details manually."
        )
        return MergedExtractionResult(
            name=None,
            address=None,
            gender=None,
            last4=None,
            source="none",
            name_source=None,
            address_source=None,
            gender_source=None,
            conflict=True,
            conflict_reason=reason,
            merged=False,
        )

    name: Optional[str] = None
    name_source: FieldSource = None
    address: Optional[str] = None
    address_source: FieldSource = None
    gender: NormalizedGender = None
    gender_source: FieldSource = None
    last4: Optional[str] = None
    last4_source: FieldSource = None

    for res in per_photo:
        if res.name:
            if name is None or (res.name_source == "qr" and name_source != "qr"):
                name = res.name
                name_source = res.name_source
        if res.address:
            if address is None or (res.address_source == "qr" and address_source != "qr"):
                address = res.address
                address_source = res.address_source
        if res.gender:
            if gender is None or (res.gender_source == "qr" and gender_source != "qr"):
                gender = res.gender
                gender_source = res.gender_source
        if res.last4:
            res_l4_source: FieldSource = "qr" if res.source == "qr" else "ocr"
            if last4 is None or (res_l4_source == "qr" and last4_source != "qr"):
                last4 = res.last4
                last4_source = res_l4_source

    if name_source == "qr" or address_source == "qr" or gender_source == "qr" or last4_source == "qr":
        overall_source: ExtractionSource = "qr"
    elif name_source == "ocr" or address_source == "ocr" or gender_source == "ocr" or last4_source == "ocr":
        overall_source = "ocr"
    else:
        overall_source = "none"

    return MergedExtractionResult(
        name=name,
        address=address,
        gender=gender,
        last4=last4,
        source=overall_source,
        name_source=name_source,
        address_source=address_source,
        gender_source=gender_source,
        conflict=False,
        conflict_reason=None,
        merged=True,
    )
