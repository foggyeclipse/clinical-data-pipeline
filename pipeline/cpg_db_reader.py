#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Load patient data from the RSS database."""

import getpass
import json
import sys
from pathlib import Path
from typing import Any

from .config import get_database_config

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:  # allows --help and offline tests without the database driver
    psycopg2 = None
    RealDictCursor = None


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

DB_CONFIG: dict[str, Any] = get_database_config()


VISIT_ID_PREVIEW_LEN = 8


SQL_PATIENT_FULL = """
SELECT DISTINCT
    p.npolis,
    z.idcase,
    z.date_z_1,
    z.date_z_2,
    z.lpu AS code_mo,
    f.nam_mok AS mo_name,
    f.nam_mop AS mo_name_full,
    sl.sl_id,
    sl.ds1,
    sl.date_1,
    sl.date_2,
    os.onk_sl_id,
    ou.onk_usl_id,
    ou.usl_tip,
    ou.lek_tip_l,
    ou.lek_tip_v,
    n015.tlek_name_l AS line_name,
    n016.tlek_name_v AS cycle_kind,
    lp.id AS lek_pr_id,
    lp.regnum,
    lp.code_sh,
    lp.date_inj,
    n020_resolved.mnn AS mnn,
    n020_resolved.mnn_resolution_status,
    n020_resolved.mnn_source_values,
    n020_resolved.n020_source_records,
    n020_resolved.n020_rows_count,
    bd.diag_date,
    bd.diag_tip,
    bd.diag_code,
    bd.diag_rslt,
    bd.rec_rslt     AS rec_rslt,
    n010.kod_igh   AS igh_marker,
    n010.igh_name  AS igh_description,
    n011.id_r_i    AS igh_result_code,
    n011.kod_r_i   AS igh_result,
    n011.r_i_name  AS igh_result_name,

    -- расшифровка стадирования
    stg.stage_code  AS stage_code,
    tstg.t_code     AS t_code,
    nstg.n_code     AS n_code,
    mstg.m_code     AS m_code,
    os.stad         AS stad_raw,
    os.onk_t        AS t_raw,
    os.onk_n        AS n_raw,
    os.onk_m        AS m_raw

FROM pacient p
JOIN z_sl z    ON p.zap_id           = z.zap_id
JOIN sl        ON z.z_sl_id          = sl.z_sl_id
JOIN onk_sl os ON sl.sl_id           = os.sl_id
LEFT JOIN onk_usl ou ON os.onk_sl_id = ou.onk_sl_id
LEFT JOIN lek_pr lp  ON ou.onk_usl_id = lp.onk_sl_id
-- n020 может содержать 2 или 4 строки на один id_lekp.
-- Агрегируем справочные варианты до одной строки на код, не используя
-- datebeg/dateend как неподтверждённые границы действия.
LEFT JOIN LATERAL (
    SELECT
        CASE
            WHEN COUNT(DISTINCT LOWER(TRIM(n.mnn))) = 1
                THEN MIN(TRIM(n.mnn))
            ELSE NULL
        END AS mnn,
        CASE
            WHEN COUNT(DISTINCT LOWER(TRIM(n.mnn))) = 0 THEN 'NOT_FOUND'
            WHEN COUNT(DISTINCT LOWER(TRIM(n.mnn))) > 1 THEN 'AMBIGUOUS'
            WHEN COUNT(DISTINCT TRIM(n.mnn)) > 1 THEN 'CASE_VARIANT'
            ELSE 'UNIQUE'
        END AS mnn_resolution_status,
        ARRAY_AGG(DISTINCT TRIM(n.mnn) ORDER BY TRIM(n.mnn))
            FILTER (WHERE n.mnn IS NOT NULL) AS mnn_source_values,
        JSONB_AGG(DISTINCT JSONB_BUILD_OBJECT(
            'id', n.id,
            'mnn', n.mnn,
            'datebeg', n.datebeg,
            'dateend', n.dateend
        )) FILTER (WHERE n.id IS NOT NULL) AS n020_source_records,
        COUNT(*) AS n020_rows_count
    FROM n020 n
    WHERE TRIM(n.id_lekp) = TRIM(lp.regnum)
) n020_resolved ON TRUE
LEFT JOIN n015       ON ou.lek_tip_l::text = n015.id_tlek_l::text
LEFT JOIN n016       ON ou.lek_tip_v::text = n016.id_tlek_v::text
LEFT JOIN b_diag bd  ON os.onk_sl_id = bd.onk_sl_id
LEFT JOIN n010
       ON bd.diag_tip = '2'
      AND bd.diag_code::text = n010.id_igh::text
LEFT JOIN n011
       ON bd.diag_tip = '2'
      AND n011.id_igh = n010.id_igh
      AND bd.diag_rslt::text = n011.id_r_i::text

-- справочник МО (f003): берём самую свежую запись по mcod
LEFT JOIN (
    SELECT DISTINCT ON (mcod)
        mcod,
        nam_mok,
        nam_mop
    FROM f003
    ORDER BY mcod, d_edit DESC NULLS LAST, id DESC
) f ON z.lpu::text = f.mcod

-- стадия (n002)
LEFT JOIN LATERAL (
    SELECT kod_st AS stage_code FROM n002
    WHERE id_st::text = os.stad
      AND (ds_st = sl.ds1 OR ds_st IS NULL OR ds_st = '')
    ORDER BY CASE
        WHEN ds_st = sl.ds1              THEN 0
        WHEN ds_st IS NULL OR ds_st = '' THEN 1
        ELSE 2
    END
    LIMIT 1
) stg ON TRUE

-- T-категория (n003)
LEFT JOIN LATERAL (
    SELECT kod_t AS t_code FROM n003
    WHERE id_t::text = os.onk_t
      AND (ds_t = sl.ds1 OR ds_t IS NULL OR ds_t = '')
    ORDER BY CASE
        WHEN ds_t = sl.ds1              THEN 0
        WHEN ds_t IS NULL OR ds_t = ''  THEN 1
        ELSE 2
    END
    LIMIT 1
) tstg ON TRUE

-- N-категория (n004)
LEFT JOIN LATERAL (
    SELECT kod_n AS n_code FROM n004
    WHERE id_n::text = os.onk_n
      AND (ds_n = sl.ds1 OR ds_n IS NULL OR ds_n = '')
    ORDER BY CASE
        WHEN ds_n = sl.ds1              THEN 0
        WHEN ds_n IS NULL OR ds_n = ''  THEN 1
        ELSE 2
    END
    LIMIT 1
) nstg ON TRUE

-- M-категория (n005)
LEFT JOIN LATERAL (
    SELECT kod_m AS m_code FROM n005
    WHERE id_m::text = os.onk_m
      AND (ds_m = sl.ds1 OR ds_m IS NULL OR ds_m = '')
    ORDER BY CASE
        WHEN ds_m = sl.ds1              THEN 0
        WHEN ds_m IS NULL OR ds_m = ''  THEN 1
        ELSE 2
    END
    LIMIT 1
) mstg ON TRUE

WHERE p.npolis = %(npolis)s
ORDER BY z.date_z_1, lp.date_inj, bd.diag_date
"""


SQL_PATIENT_USL = """
SELECT
    u.sl_id          AS sl_id,
    u.code_usl       AS code_usl,
    v.name           AS usl_name,
    u.kol_usl        AS kol_usl,
    u.date_in        AS date_in,
    u.date_out       AS date_out
FROM usl u
JOIN sl         ON u.sl_id = sl.sl_id::text
JOIN z_sl z     ON sl.z_sl_id = z.z_sl_id
JOIN pacient p  ON z.zap_id = p.zap_id
LEFT JOIN v001 v ON v.s_code = u.code_usl
WHERE p.npolis = %(npolis)s
  AND u.code_usl IS NOT NULL
  AND u.code_usl <> ''
ORDER BY u.sl_id, u.code_usl
"""


SQL_POLISY_SINCE = """
SELECT p.npolis, MIN(z.date_z_1::date) AS first_visit
FROM pacient p
JOIN z_sl z ON p.zap_id = z.zap_id
GROUP BY p.npolis
HAVING MIN(z.date_z_1::date) >= %(since)s
ORDER BY first_visit DESC
"""


# ─────────────────────────────────────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_connection():
    """Open a connection to the RSS database."""
    global psycopg2, RealDictCursor
    if psycopg2 is None:
        try:
            import psycopg2 as driver
            from psycopg2.extras import RealDictCursor as dict_cursor
        except ImportError as exc:
            raise RuntimeError(
                "Install psycopg2-binary to read from the RSS database"
            ) from exc
        psycopg2 = driver
        RealDictCursor = dict_cursor
    connection_config: dict[str, Any] = DB_CONFIG.copy()
    if not connection_config["password"]:
        connection_config["password"] = getpass.getpass("PostgreSQL password: ")
    return psycopg2.connect(**connection_config)


def _row_to_usl_dict(u: dict) -> dict:
    """Convert a service row into an usl_list dictionary."""
    return {
        "code_usl": u.get("code_usl"),
        "usl_name": u.get("usl_name"),
        "kol_usl":  float(u["kol_usl"]) if u.get("kol_usl") is not None else None,
        "date_in":  str(u["date_in"]) if u.get("date_in") else None,
        "date_out": str(u["date_out"]) if u.get("date_out") else None,
    }


def _print_stage_per_visit(rows: list[dict]) -> None:
    """Print a diagnostic summary of stage and TNM values for each visit."""
    seen = set()
    for r in rows:
        key = (r.get("onk_sl_id"), r.get("date_1"))
        if key in seen:
            continue
        seen.add(key)
        visit_id = (r.get("onk_sl_id") or "")[:VISIT_ID_PREVIEW_LEN]
        print(
            f"  визит {visit_id} | "
            f"{r.get('date_1')} | "
            f"стадия={r.get('stage_code') or '?'} ({r.get('stad_raw')}) | "
            f"T={r.get('t_code') or '?'} ({r.get('t_raw')}) | "
            f"N={r.get('n_code') or '?'} | "
            f"M={r.get('m_code') or '?'}"
        )


def _print_usl_summary(rows: list[dict]) -> None:
    """Print service-list counts by visit and in total."""
    with_usl = sum(1 for r in rows if r.get("usl_list"))
    total_usl = sum(len(r.get("usl_list") or []) for r in rows)
    print(f"  Услуг: {total_usl} (у {with_usl} визитов)")


# ─────────────────────────────────────────────────────────────────────────────
# Public functions
# ─────────────────────────────────────────────────────────────────────────────

def load_patient_usl(npolis: str) -> dict:
    """Load medical services for all patient sl_id values."""
    conn = _get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(SQL_PATIENT_USL, {"npolis": npolis})
            rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    result = {}
    for r in rows:
        sl_id = r.get("sl_id")
        if not sl_id:
            continue
        result.setdefault(sl_id, []).append(_row_to_usl_dict(r))
    return result


def load_patient_raw(npolis: str) -> list[dict]:
    """Load the patient history as a flat list of records."""
    conn = _get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(SQL_PATIENT_FULL, {"npolis": npolis})
            rows = [dict(r) for r in cur.fetchall()]
            cur.execute(SQL_PATIENT_USL, {"npolis": npolis})
            usl_rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    usl_by_sl = {}
    for u in usl_rows:
        sl_id = u.get("sl_id")
        if not sl_id:
            continue
        usl_by_sl.setdefault(sl_id, []).append(_row_to_usl_dict(u))

    for r in rows:
        r["usl_list"] = usl_by_sl.get(r.get("sl_id"), [])
    return rows


def select_polisy_since(since_date: str) -> list[tuple[str, str]]:
    """List patients whose first RSS visit is on or after the given date."""
    conn = _get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(SQL_POLISY_SINCE, {"since": since_date})
            return [(r[0], str(r[1])) for r in cur.fetchall()]
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main(argv: list[str]) -> int:
    """Export one patient or list patients first seen from the specified date."""
    if not argv:
        print("Usage: python cpg_db_reader.py <npolis> | --list-since YYYY-MM-DD")
        return 1

    if argv[0] == "--list-since":
        since = argv[1] if len(argv) > 1 else "2022-01-01"
        try:
            polisy = select_polisy_since(since)
        except Exception as e:
            print(f"Query failed: {e}")
            return 1
        if not polisy:
            print(f"No patients found with a first visit on or after {since}")
            return 0
        print(f"# Пациенты с первым визитом в РСС ≥ {since}")
        for p, d in polisy:
            print(f"{p}\t{d}")
        print(f"\nВсего: {len(polisy)}")
        return 0

    npolis = argv[0]
    rows = load_patient_raw(npolis)

    if not rows:
        print(f"Patient with policy ID {npolis} was not found")
        return 0

    out_path = Path(f"patient_{npolis}.json")
    out_path.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"Записано {len(rows)} строк в {out_path}")
    _print_stage_per_visit(rows)
    _print_usl_summary(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
