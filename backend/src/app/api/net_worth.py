import shutil
import tempfile
import zipfile
from pathlib import Path
from fastapi import APIRouter, Depends, File, UploadFile, HTTPException
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy.orm import Session
from app.database import get_db
from app.ingestion.net_worth_sheet import read_net_worth_workbook
from app.models.net_worth import NetWorthSnapshot
from app.schemas.net_worth import NetWorthSnapshotOut, NetWorthImportResult

router = APIRouter(tags=["net-worth"])


@router.get("/net-worth", response_model=list[NetWorthSnapshotOut])
def list_snapshots(db: Session = Depends(get_db)):
    return db.query(NetWorthSnapshot).order_by(NetWorthSnapshot.date).all()


@router.post("/net-worth/import", response_model=NetWorthImportResult)
async def import_sheet(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Load the net-worth sheet (.xlsx). The sheet holds the whole history, so an
    import replaces every stored snapshot rather than merging into them."""
    if Path(file.filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(status_code=400, detail="Upload the sheet as an .xlsx file (Google Sheets: File → Download → Microsoft Excel).")

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name
    try:
        result = read_net_worth_workbook(tmp_path)
    except (zipfile.BadZipFile, InvalidFileException, KeyError):
        raise HTTPException(status_code=400, detail="Couldn't open that file as an Excel workbook.")
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    if not result.snapshots:
        raise HTTPException(status_code=422, detail="No snapshot tabs found. Each tab should be named for a date (like \"9oct26\") and have a row labelled Total in column A.")

    db.query(NetWorthSnapshot).delete()
    db.add_all(NetWorthSnapshot(date=s.date, total=s.total, sheet_tab=s.sheet_tab) for s in result.snapshots)
    db.commit()
    return NetWorthImportResult(
        imported=len(result.snapshots),
        skipped=result.skipped,
        first_date=result.snapshots[0].date,
        last_date=result.snapshots[-1].date,
    )
