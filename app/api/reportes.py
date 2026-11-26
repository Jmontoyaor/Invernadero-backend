from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response

from ..esquemas.reportes import ReporteSalida
from ..reportes import generador

router = APIRouter(prefix="/api/reports", tags=["reportes"])


@router.get("", response_model=ReporteSalida)
def reporte(desde: datetime | None = Query(None, alias="from"), hasta: datetime | None = Query(None, alias="to"),
            device_id: str | None = None, format: Literal["json", "csv"] = "json"):
    """Resumen del periodo (por defecto las ultimas 24 h). `format=csv` descarga una tabla plana."""
    datos = generador.generar(desde, hasta, device_id)
    if format == "csv":
        return Response(generador.a_csv(datos), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="reporte_invernadero.csv"'})
    return datos
