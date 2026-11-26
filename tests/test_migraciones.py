from sqlalchemy import create_engine, inspect, text

from app.db.sesion import ejecutar_migraciones
from app.modelos import Base


def test_alembic_upgrade_head_crea_todas_las_tablas_del_modelo_en_un_sqlite_temporal(tmp_path):
    url = f"sqlite:///{tmp_path / 'migrada.db'}"
    ejecutar_migraciones(url)
    motor = create_engine(url)
    insp = inspect(motor)
    assert set(insp.get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
    for nombre, tabla in Base.metadata.tables.items():
        assert {c["name"] for c in insp.get_columns(nombre)} == {c.name for c in tabla.columns}
    indices = {i["name"] for i in insp.get_indexes("readings")}
    assert "ix_readings_device_sensor_ts" in indices
    with motor.connect() as c:
        assert c.execute(text("select version_num from alembic_version")).scalar() == "0001"


def test_las_restricciones_unicas_de_la_migracion_impiden_lecturas_y_comandos_repetidos(tmp_path):
    import pytest
    from sqlalchemy.exc import IntegrityError

    url = f"sqlite:///{tmp_path / 'u.db'}"
    ejecutar_migraciones(url)
    motor = create_engine(url)
    with motor.begin() as c:
        c.execute(text("insert into devices (id, name, zone, active, created_at) values ('N','','',1,'2026-01-01')"))
        c.execute(text("insert into readings (device_id, seq, boot, ts, ts_received, sensor, value, unit) "
                       "values ('N',1,1,'2026-01-01','2026-01-01','ph',6,'pH')"))
    with pytest.raises(IntegrityError):
        with motor.begin() as c:
            c.execute(text("insert into readings (device_id, seq, boot, ts, ts_received, sensor, value, unit) "
                           "values ('N',1,1,'2026-01-01','2026-01-01','ph',7,'pH')"))
