"""처리 상태 변경 이력.

판매글의 처리 상태를 바꿀 때마다 "언제, 무엇에서 무엇으로" 바꿨는지 한 줄씩 남긴다.
통계표의 기간별 조치 실적(예: 11월 차단요청 건수)은 이 이력으로 센다.
이력 기능이 생기기 전에 처리한 글은 이력이 없으므로, 통계에서는 '마지막으로 바꾼 때 지금 상태로 한 번 바꾼 것'으로 본다.
"""
from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime

FIELDS = ["uid", "link", "at", "old", "new", "src"]


def ensure_table(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS review_log(uid TEXT PRIMARY KEY, link TEXT, at TEXT, old TEXT, new TEXT, src TEXT)")
    db.execute("CREATE INDEX IF NOT EXISTS review_log_link ON review_log(link)")
    db.execute("CREATE INDEX IF NOT EXISTS review_log_at ON review_log(at)")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(db: sqlite3.Connection, link: str, old: str, new: str, at: str | None = None, src: str = "화면") -> None:
    db.execute("INSERT INTO review_log(uid,link,at,old,new,src) VALUES(?,?,?,?,?,?)",
               (secrets.token_hex(8), link, (at or now())[:19], old or "", new or "", src))


def set_review(db: sqlite3.Connection, link: str, new: str, src: str = "화면") -> bool:
    """처리 상태를 바꾸고 이력을 남긴다. 실제로 바뀌었으면 True."""
    row = db.execute("SELECT COALESCE(review,'') FROM posts WHERE link=?", (link,)).fetchone()
    if row is None:
        return False
    old = row[0]
    if old == (new or ""):
        return False
    at = now()
    db.execute("UPDATE posts SET review=?, review_at=? WHERE link=?", (new, at, link))
    log(db, link, old, new, at, src)
    return True


def export_items(db: sqlite3.Connection, links: set[str]) -> list[dict]:
    cur = db.execute("SELECT uid,link,at,old,new,src FROM review_log ORDER BY at")
    return [dict(zip(FIELDS, r)) for r in cur if r[1] in links]


def import_items(db: sqlite3.Connection, items) -> tuple[int, set[str]]:
    """같은 이력(uid)은 건너뛰고 새 것만 더한다. (추가 수, 이력이 들어 있던 링크들)"""
    added, links = 0, set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        uid, link = str(it.get("uid") or "")[:32], str(it.get("link") or "")
        if not uid or not link.startswith(("http://", "https://")):
            continue
        links.add(link)
        new, old = str(it.get("new") or "")[:20], str(it.get("old") or "")[:20]
        at = str(it.get("at") or "")[:19]
        if not at:
            continue
        cur = db.execute("INSERT OR IGNORE INTO review_log(uid,link,at,old,new,src) VALUES(?,?,?,?,?,?)",
                         (uid, link, at, old, new, str(it.get("src") or "가져오기")[:20]))
        added += cur.rowcount > 0
    return added, links


def events(db: sqlite3.Connection, base: str) -> list[dict]:
    """통계용 조치 이력: base 조건의 판매글에 대해 (링크, 시각, 이전, 이후, 출처).
    이력이 하나도 없는 처리된 글은 마지막 변경 시각(review_at, 없으면 최초 발견일)에 지금 상태로 바꾼 것으로 본다."""
    out = []
    logged = set()
    for link, at, old, new, src in db.execute(
            f"SELECT link,at,old,new,src FROM review_log WHERE link IN (SELECT link FROM posts WHERE {base}) ORDER BY at"):
        out.append({"link": link, "at": at, "old": old, "new": new, "src": src})
        logged.add(link)
    for link, review, rat, first in db.execute(
            f"SELECT link, review, review_at, first_seen FROM posts WHERE {base} AND COALESCE(review,'')<>''"):
        if link not in logged:
            out.append({"link": link, "at": (rat or first or "")[:19], "old": "", "new": review, "src": "이력 기능 이전"})
    out.sort(key=lambda e: e["at"])
    return out
