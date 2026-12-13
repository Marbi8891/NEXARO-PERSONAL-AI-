"""Archivos: el almacenamiento común de NEXARO (ADR-0030).

Solo el propietario: un archivo ajeno responde 404, igual que uno inexistente. La subida es el
cuerpo crudo (como `/documents/pdf`) con el tipo en `Content-Type`; es la única ruta que puede
superar `MAX_BODY_BYTES`, hasta `FILE_MAX_BYTES`. La descarga siempre es un adjunto.
"""

from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import FileUpdateRequest
from nexaro_core import files
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from nexaro_core.files.archive import MAX_ARCHIVE_BYTES, InvalidArchiveError, inspect_archive

router = APIRouter(prefix="/api/files", tags=["files"])

STATUS: dict[type[files.FileStorageError], int] = {
    files.StoredFileNotFoundError: 404,
    files.FileTooLargeError: 413,
    files.QuotaExceededError: 413,
    files.UnsupportedFileTypeError: 415,
    files.InvalidFileError: 422,
}


def _error(exc: files.FileStorageError) -> HTTPException:
    return HTTPException(status_code=STATUS.get(type(exc), 422), detail=str(exc))


@router.get("")
def list_files(
    user: CurrentUser,
    ctx: Ctx,
    project_id: Annotated[str | None, Query(max_length=64)] = None,
    kind: Annotated[str | None, Query(pattern="^(data|document)$")] = None,
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {
            "files": files.list_files(db, user["id"], project_id=project_id, kind=kind),
            "usage": {
                **files.usage(db, user["id"]),
                "quota_bytes": ctx.settings.file_quota_bytes,
                "max_file_bytes": ctx.settings.file_max_bytes,
                "max_files": files.MAX_FILES_PER_USER,
            },
        }


@router.post("", status_code=201)
async def upload(
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
    name: Annotated[str, Query(min_length=1, max_length=255)],
    project_id: Annotated[str | None, Query(max_length=64)] = None,
    source: Annotated[str, Query(max_length=20)] = "files",
) -> dict[str, Any]:
    validate_origin(request, ctx)
    data = await request.body()
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            stored = files.store_file(
                db,
                user["id"],
                name=name,
                content_type=request.headers.get("content-type"),
                data=data,
                max_bytes=ctx.settings.file_max_bytes,
                quota_bytes=ctx.settings.file_quota_bytes,
                project_id=project_id,
                source=source,
            )
            record_event(
                db,
                "file.upload",
                "success",
                actor_user_id=user["id"],
                target_type="file",
                target_id=stored["id"],
                ip=client_ip(request),
                details={"kind": stored["kind"], "size": stored["size_bytes"], "source": source},
            )
    except files.FileStorageError as exc:
        raise _error(exc) from None
    return stored


@router.post("/import-zip", status_code=201)
async def import_zip(
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
    project_id: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Importa ZIP de forma acotada; guarda cada archivo compatible en una sola transacción."""
    validate_origin(request, ctx)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    accepted_types = {
        "application/zip",
        "application/x-zip-compressed",
        "application/octet-stream",
    }
    if content_type not in accepted_types:
        raise HTTPException(status_code=415, detail="Se esperaba un archivo ZIP")
    data = await request.body()
    if len(data) > MAX_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="El ZIP supera el límite de 100 MB")
    try:
        archive = inspect_archive(data, max_file_bytes=ctx.settings.file_max_bytes)
    except InvalidArchiveError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    created: list[dict[str, Any]] = []
    skipped = archive.skipped
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            for entry in archive.entries:
                try:
                    stored = files.store_file(
                        db,
                        user["id"],
                        name=entry.name,
                        content_type=entry.mime_type,
                        data=entry.data,
                        max_bytes=ctx.settings.file_max_bytes,
                        quota_bytes=ctx.settings.file_quota_bytes,
                        project_id=project_id,
                        source="files",
                    )
                except files.InvalidFileError:
                    skipped += 1
                    continue
                created.append(stored)
            if not created:
                raise HTTPException(status_code=422, detail="No hay archivos válidos para importar")
            record_event(
                db,
                "file.import_zip",
                "success",
                actor_user_id=user["id"],
                target_type="file_archive",
                target_id=None,
                ip=client_ip(request),
                details={
                    "imported": len(created),
                    "skipped": skipped,
                    "expanded_bytes": archive.expanded_bytes,
                },
            )
    except files.FileStorageError as exc:
        raise _error(exc) from None

    return {
        "imported": len(created),
        "skipped": skipped,
        "expanded_bytes": archive.expanded_bytes,
        "files": created,
    }


@router.get("/{file_id}")
def get_file(file_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return files.get_file(db, user["id"], file_id)
    except files.FileStorageError as exc:
        raise _error(exc) from None


@router.get("/{file_id}/content")
def download(file_id: str, user: CurrentUser, ctx: Ctx) -> Response:
    try:
        with ctx.database.connect() as db:
            meta, data = files.read_file(db, user["id"], file_id)
    except files.FileStorageError as exc:
        raise _error(exc) from None
    charset = "" if meta["mime_type"] == "application/pdf" else "; charset=utf-8"
    return Response(
        content=data,
        media_type=f"{meta['mime_type']}{charset}",
        headers={
            # Siempre adjunto: el navegador nunca lo interpreta como una página de NEXARO.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(meta['name'])}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.patch("/{file_id}")
def update(
    file_id: str, body: FileUpdateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return files.update_file(db, user["id"], file_id, body.model_dump(exclude_unset=True))
    except files.FileStorageError as exc:
        raise _error(exc) from None


@router.delete("/{file_id}", status_code=204)
def delete(file_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            files.delete_file(db, user["id"], file_id)
            record_event(
                db,
                "file.delete",
                "success",
                actor_user_id=user["id"],
                target_type="file",
                target_id=file_id,
                ip=client_ip(request),
            )
    except files.FileStorageError as exc:
        raise _error(exc) from None
    return Response(status_code=204)
