import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.models import User
from app.schemas import IdAutofillFieldSources, IdAutofillOut
from app.services.aadhaar_qr_ocr import extract_multiple_photos
from app.services.audit import write_audit_log

router = APIRouter(prefix="/api/id-autofill", tags=["id-autofill"])

ALLOWED_MIME_TYPES = {"image/jpeg", "image/jpg", "image/png"}
ALLOWED_SUFFIXES = {".jpg", ".jpeg", ".png"}
MAX_PHOTOS_PER_SCAN = 10


async def _write_temp_photo(upload: UploadFile) -> Path:
    content_type = (upload.content_type or "").lower()
    suffix = Path(upload.filename or "").suffix.lower()

    if content_type not in ALLOWED_MIME_TYPES or suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only JPG and PNG photos are allowed.",
        )

    payload = await upload.read()
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One of the uploaded photos is empty.",
        )
    if len(payload) > settings.id_upload_max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Photo exceeds the maximum allowed size (10 MB).",
        )

    fd, raw_temp_path = tempfile.mkstemp(prefix="idscan_", suffix=suffix)
    temp_path = Path(raw_temp_path)
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            tmp_file.write(payload)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    finally:
        del payload

    return temp_path


@router.post("", response_model=IdAutofillOut)
async def extract_from_photos(
    files: list[UploadFile] = File(default=[]),
    consent: bool = Form(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IdAutofillOut:
    """
    Milestones 1 & 2: Single or multi-photo Aadhaar autofill endpoint wrapping `test_qr.py`.
    - Logged-in staff/admin only.
    - Requires explicit guest consent (`consent=true`).
    - Accepts one or multiple JPG/PNG photos (`files`).
    - For each photo: QR first, OCR fallback if QR fails or name/address missing.
    - Merges safely: QR overrides OCR; empty values never overwrite filled ones.
    - Conflicts on names or last 4 digits return `conflict=true`, `merged=false` without merging.
    - Deletes ALL temporary photo files in `finally`, even on errors.
    - Never saves or logs full Aadhaar, VID, QR text, OCR text, photo, or face photo.
    - Never labels results "verified" (QR signature is not checked).
    """
    if not consent:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Guest consent is required before scanning ID photos.",
        )

    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload at least one JPG or PNG photo.",
        )

    if len(files) > MAX_PHOTOS_PER_SCAN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can upload up to {MAX_PHOTOS_PER_SCAN} photos at a time.",
        )

    temp_paths: list[Path] = []
    try:
        for upload in files:
            temp_paths.append(await _write_temp_photo(upload))

        result = extract_multiple_photos(temp_paths)

        # Log only non-PII operational metadata.
        write_audit_log(
            db,
            actor=current_user,
            action="id_autofill.scanned",
            entity_type="id_autofill",
            entity_id=None,
            details={
                "consentGiven": True,
                "photoCount": len(temp_paths),
                "source": result.source,
                "hasName": bool(result.name),
                "hasAddress": bool(result.address),
                "hasGender": bool(result.gender),
                "hasLast4": bool(result.last4),
                "conflict": result.conflict,
            },
        )
        db.commit()

        return IdAutofillOut(
            name=result.name,
            address=result.address,
            gender=result.gender,
            last4=result.last4,
            source=result.source,
            field_sources=IdAutofillFieldSources(
                name=result.name_source,
                address=result.address_source,
                gender=result.gender_source,
            ),
            conflict=result.conflict,
            conflict_reason=result.conflict_reason,
            merged=result.merged,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Could not read details from the photo. Please enter guest details manually.",
        ) from exc
    finally:
        for upload in files:
            await upload.close()
        for path in temp_paths:
            path.unlink(missing_ok=True)
