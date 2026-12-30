"""Private attachment storage. Access always goes through the SRM API."""

from pathlib import Path, PurePosixPath
import re
from shutil import copyfileobj
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from backend.core.product import FILE_TYPES
from backend.core.rbac import can_view, deny, field_visible, require, require_feature
from backend.models import Supplier, SupplierAttachment
from backend.services.audit import record_diff
from backend.services.serialization import columns


CATEGORIES = {"资格证明", "营业执照", "其他"}


def max_file_bytes(actor):
    return int(actor.product.rules.attachment_max_mb * 1024 * 1024)


def size_error(actor):
    return f"单个附件不得超过 {actor.product.rules.attachment_max_mb:g} MB"


def attachment_data(row):
    return {key: value for key, value in columns(row).items() if key != "storage_name"}


def readable_supplier(session, actor, supplier_id):
    require_feature(actor, "enable_attachments")
    require(actor, "read_attachments")
    supplier = session.get(Supplier, supplier_id)
    if supplier is None or not can_view(actor, supplier):
        raise HTTPException(404, "供应商不存在或不可见")
    if not field_visible(actor, supplier, "attachments"):
        deny()
    return supplier


def list_attachments(session, supplier_id):
    rows = session.scalars(select(SupplierAttachment).where(
        SupplierAttachment.supplier_id == supplier_id
    ).order_by(SupplierAttachment.id.desc()))
    return [attachment_data(row) for row in rows]


def save_attachment(session, actor, supplier, directory, upload, category):
    filename = PurePosixPath((upload.filename or "").replace("\\", "/")).name
    extension = Path(filename).suffix.lower()
    if (extension not in actor.product.rules.attachment_allowed_exts or len(filename) > 255
            or any(ord(char) < 32 or ord(char) == 127 for char in filename)):
        raise HTTPException(422, "附件名称或扩展名不受支持")
    if category not in CATEGORIES:
        raise HTTPException(422, "请选择有效附件分类")
    if not upload.size:
        raise HTTPException(422, "附件不能为空")
    if upload.size > max_file_bytes(actor):
        raise HTTPException(413, size_error(actor))

    directory.mkdir(parents=True, exist_ok=True)
    storage_name = uuid4().hex + extension
    path = directory / storage_name
    created = False
    try:
        with path.open("xb") as destination:
            created = True
            copyfileobj(upload.file, destination, length=64 * 1024)
        row = SupplierAttachment(
            supplier_id=supplier.id, storage_name=storage_name, original_filename=filename,
            size_bytes=upload.size, content_type=FILE_TYPES[extension], category=category,
            uploaded_by=actor.user.id, client_source=actor.client_source,
        )
        session.add(row)
        session.flush()
        data = attachment_data(row)
        fields = {"attachment_id": data["id"], **{
            key: data[key] for key in ("original_filename", "size_bytes", "content_type", "category", "uploaded_by")
        }}
        # Keep the existing audit target constraint and use the owning supplier ID.
        record_diff(session, actor, "upload_attachment", "supplier", supplier.id, supplier, fields)
        session.commit()
    except Exception:
        session.rollback()
        if created:
            path.unlink(missing_ok=True)
        raise
    return data


def get_attachment(session, supplier_id, attachment_id, directory):
    row = session.scalar(select(SupplierAttachment).where(
        SupplierAttachment.id == attachment_id, SupplierAttachment.supplier_id == supplier_id,
    ))
    if (row is None or not re.fullmatch(r"[0-9a-f]{32}\.[a-z]+", row.storage_name)
            or Path(row.storage_name).suffix not in FILE_TYPES):
        raise HTTPException(404, "附件不存在")
    path = directory / row.storage_name
    if path.is_symlink() or not path.is_file():
        raise HTTPException(404, "附件不存在")
    return row, path
