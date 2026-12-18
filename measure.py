"""사진으로 길이 재기: 측정 기록 저장·조회.

직원이 판매글 사진을 직접 넣고, 기준 물건(동전·A4·상자 등)의 양 끝과 물고기의 양 끝을 찍어
잰 결과를 판매글(링크)별로 남긴다. 사진은 긴 변 1600px 이하 JPEG 로 줄여 DB 에 함께 저장한다.
"""
from __future__ import annotations

import base64
import json
import secrets
import sqlite3
from datetime import datetime

FIELDS = ["uid", "link", "created", "species", "sp_name", "metric", "ref_label", "ref_cm", "ref_px",
          "fish_px", "value_cm", "lim", "verdict", "note", "points", "image"]
VERDICTS = {"위반 의심", "기준선 근처", "기준 이상", "판정 불가"}
MAX_IMAGE = 4 * 1024 * 1024   # data URL 길이 상한 (약 3MB 사진)


def ensure_table(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS measures(
        uid TEXT PRIMARY KEY, link TEXT, created TEXT, species TEXT, sp_name TEXT, metric TEXT,
        ref_label TEXT, ref_cm REAL, ref_px REAL, fish_px REAL, value_cm REAL, lim REAL,
        verdict TEXT, note TEXT, points TEXT, image TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS measures_link ON measures(link)")


def verdict_of(value_cm: float, lim: float | None, margin: float = 0.15) -> str:
    """금지체장은 'lim 이하 금지'. 사진 측정 오차(±15%)를 감안해 세 단계로 나눈다."""
    if not lim or value_cm <= 0:
        return "판정 불가"
    if value_cm <= lim * (1 - margin):
        return "위반 의심"
    if value_cm <= lim * (1 + margin):
        return "기준선 근처"
    return "기준 이상"


def _num(v, lo=0.0, hi=1e7) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if lo < f < hi else None


def _check_image(img: str) -> str:
    if not isinstance(img, str) or not img.startswith(("data:image/jpeg;base64,", "data:image/png;base64,")):
        raise ValueError("사진 형식이 올바르지 않습니다.")
    if len(img) > MAX_IMAGE:
        raise ValueError("사진이 너무 큽니다.")
    try:
        base64.b64decode(img.split(",", 1)[1], validate=True)
    except ValueError:
        raise ValueError("사진 데이터가 손상되었습니다.")
    return img


def save(db: sqlite3.Connection, m: dict) -> dict:
    link = str(m.get("link") or "")
    if not link.startswith(("http://", "https://")):
        raise ValueError("판매글 링크가 없습니다.")
    ref_cm, ref_px, fish_px = _num(m.get("ref_cm")), _num(m.get("ref_px")), _num(m.get("fish_px"))
    if not (ref_cm and ref_px and fish_px):
        raise ValueError("기준 물건과 물고기를 모두 찍어야 합니다.")
    value = round(fish_px / ref_px * ref_cm, 1)          # 화면 계산과 같은 식으로 다시 계산해 저장
    lim = _num(m.get("lim"))
    pts = m.get("points") or {}   # approx: '대략' 기준 물건(소주병·손바닥 등)이면 오차 ±25%
    rec = {
        "uid": str(m.get("uid") or secrets.token_hex(8))[:32],
        "link": link,
        "created": str(m.get("created") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))[:19],
        "species": str(m.get("species") or "")[:40],
        "sp_name": str(m.get("sp_name") or "")[:40],
        "metric": str(m.get("metric") or "전장")[:20],
        "ref_label": str(m.get("ref_label") or "")[:60],
        "ref_cm": ref_cm, "ref_px": ref_px, "fish_px": fish_px, "value_cm": value, "lim": lim,
        "verdict": verdict_of(value, lim, 0.25 if isinstance(pts, dict) and pts.get("approx") else 0.15),
        "note": str(m.get("note") or "")[:1000],
        "points": json.dumps(pts if isinstance(pts, dict) else {}, ensure_ascii=False),
        "image": _check_image(m.get("image")),
    }
    db.execute(f"INSERT OR REPLACE INTO measures({','.join(FIELDS)}) VALUES({','.join('?' * len(FIELDS))})",
               [rec[k] for k in FIELDS])
    db.commit()
    out = dict(rec)
    out.pop("image")
    out["points"] = pts
    return out


def _row(cols, r, with_image=True) -> dict:
    d = dict(zip(cols, r))
    try:
        d["points"] = json.loads(d.get("points") or "{}")
    except ValueError:
        d["points"] = {}
    if not with_image:
        d.pop("image", None)
    return d


def list_for(db: sqlite3.Connection, link: str) -> list[dict]:
    cur = db.execute("SELECT * FROM measures WHERE link=? ORDER BY created DESC", (link,))
    cols = [c[0] for c in cur.description]
    return [_row(cols, r) for r in cur]


def delete(db: sqlite3.Connection, uid: str) -> bool:
    n = db.execute("DELETE FROM measures WHERE uid=?", (uid,)).rowcount
    db.commit()
    return n > 0


def summary(m: dict) -> str:
    """'참가자미 전장 17.8cm (기준 20cm 이하 금지) → 위반 의심' 형태."""
    lim = f" (기준 {m['lim']:g}cm 이하 금지)" if m.get("lim") else ""
    return f"{m.get('sp_name') or '어종 미지정'} {m.get('metric') or ''} {m['value_cm']:.1f}cm{lim} → {m.get('verdict')}"


def summaries(db: sqlite3.Connection, links: list[str]) -> dict[str, dict]:
    """목록 화면·엑셀용: 링크별 측정 개수와 최근 측정 요약 (사진 제외)."""
    out: dict[str, dict] = {}
    for i in range(0, len(links), 500):
        part = links[i:i + 500]
        cur = db.execute(f"""SELECT link,sp_name,metric,value_cm,lim,verdict,created FROM measures
                             WHERE link IN ({','.join('?' * len(part))}) ORDER BY created""", part)
        for link, sp, metric, val, lim, verdict, created in cur:
            m = {"sp_name": sp, "metric": metric, "value_cm": val, "lim": lim, "verdict": verdict, "created": created}
            o = out.setdefault(link, {"count": 0})
            o["count"] += 1
            o["last"] = m
            o["text"] = summary(m)
    return out


def export_all(db: sqlite3.Connection, links: set[str] | None = None) -> list[dict]:
    cur = db.execute("SELECT * FROM measures ORDER BY created")
    cols = [c[0] for c in cur.description]
    return [_row(cols, r) for r in cur if links is None or r[cols.index("link")] in links]


def import_all(db: sqlite3.Connection, items) -> tuple[int, int]:
    """같은 측정(uid)은 건너뛰고 새 측정만 더한다. (추가, 건너뜀)"""
    added = skipped = 0
    for m in items if isinstance(items, list) else []:
        if not isinstance(m, dict) or not m.get("uid"):
            skipped += 1
            continue
        if db.execute("SELECT 1 FROM measures WHERE uid=?", (str(m["uid"])[:32],)).fetchone():
            continue
        try:
            save(db, m)
            added += 1
        except ValueError:
            skipped += 1
    return added, skipped
