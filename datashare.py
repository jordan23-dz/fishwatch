"""처리 기록 내보내기·가져오기 (기관 안에서 다른 직원에게 넘겨줄 때).

파일(.fwdata)은 UTF-8 JSON 이고 판매글·판정·처리 상태와 사진으로 잰 기록(사진 포함)만 담는다. API 키·설정은 넣지 않는다.
PC 앱과 안드로이드 앱이 같은 형식을 쓴다.

가져올 때 같은 글(링크)이 이미 있으면:
  - 처리 상태: 더 최근에 바뀐 쪽(review_at)을 남긴다
  - 판정·제목 등 내용: 더 최근에 확인한 쪽(last_seen)을 남긴다
  - 최초 발견: 더 이른 날, 마지막 확인: 더 늦은 날
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from paths import VERSION

FORMAT = "fishwatch-data"
FIELDS = ["link", "site", "source", "query", "title", "description", "post_date", "first_seen", "last_seen",
          "sev", "findings", "extra", "review", "review_at"]
STATUSES = {"", "검토중", "차단요청", "차단완료", "수사의뢰", "보류", "오탐", "확인완료"}


def export_data(db: sqlite3.Connection, exporter: str = "") -> dict:
    cols = [c[0] for c in db.execute("SELECT * FROM posts LIMIT 0").description]
    posts = []
    for row in db.execute("SELECT * FROM posts WHERE COALESCE(demo,0)=0 ORDER BY first_seen"):
        p = dict(zip(cols, row))
        out = {k: p.get(k) for k in FIELDS}
        for k in ("findings", "extra"):
            try:
                out[k] = json.loads(out[k] or ("[]" if k == "findings" else "{}"))
            except ValueError:
                out[k] = [] if k == "findings" else {}
        posts.append(out)
    import measure
    links = {p["link"] for p in posts}
    measures = measure.export_all(db, links)   # 사진으로 잰 기록(사진 포함)
    import reviewlog
    rlog = reviewlog.export_items(db, links)   # 처리 상태 변경 이력
    return {"format": FORMAT, "version": 2, "measures": measures, "measure_count": len(measures), "review_log": rlog, "app": f"FishWatch {VERSION} (PC)", "exporter": exporter,
            "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "count": len(posts), "posts": posts}


def _s(v) -> str:
    return "" if v is None else str(v)


def import_data(db: sqlite3.Connection, data: dict) -> dict:
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("posts"), list):
        raise ValueError("FishWatch 처리 기록 파일이 아닙니다.")
    added = status_changed = content_updated = same = skipped = kept_local = 0
    # 예시 데이터는 실제 기록과 섞이지 않게 지운다(실제 점검 때와 같다)
    demo_removed = db.execute("DELETE FROM posts WHERE demo=1").rowcount if data["posts"] else 0
    import reviewlog
    l_added, l_links = reviewlog.import_items(db, data.get("review_log"))   # 처리 이력(같은 것은 건너뜀)
    for p in data["posts"]:
        if not isinstance(p, dict) or not str(p.get("link", "")).startswith(("http://", "https://")):
            skipped += 1
            continue
        review = _s(p.get("review"))
        if review == "제보함":
            review = "수사의뢰"
        if review not in STATUSES:
            review = ""
        rec = {k: p.get(k) for k in FIELDS}
        rec["review"] = review
        rec["findings"] = json.dumps(p.get("findings") or [], ensure_ascii=False) if not isinstance(p.get("findings"), str) else p["findings"]
        rec["extra"] = json.dumps(p.get("extra") or {}, ensure_ascii=False) if not isinstance(p.get("extra"), str) else p["extra"]
        cur = db.execute("SELECT first_seen,last_seen,review,review_at FROM posts WHERE link=?", (rec["link"],)).fetchone()
        if not cur:
            db.execute(f"INSERT INTO posts({','.join(FIELDS)},demo) VALUES({','.join('?' * len(FIELDS))},0)",
                       [rec[k] for k in FIELDS])
            added += 1
            continue
        first, last, lrev, lat = (_s(x) for x in cur)
        changed = False
        # 처리 상태: 더 최근에 바뀐 쪽
        rat = _s(rec.get("review_at"))
        if review != lrev and (rat > lat or (review and not lrev and not lat)):
            db.execute("UPDATE posts SET review=?, review_at=? WHERE link=?", (review, rat or None, rec["link"]))
            if rec["link"] not in l_links:   # 이력이 없는 파일(이전 버전·안드로이드)이면 바뀐 사실만 남긴다
                reviewlog.log(db, rec["link"], lrev, review, rat or None, "가져오기")
            status_changed += 1
            changed = True
        elif review != lrev:
            kept_local += 1   # 이 컴퓨터에서 더 나중에 바꾼 상태라 그대로 둔다
        # 판정·내용: 더 최근에 확인한 쪽
        if _s(rec.get("last_seen")) > last:
            db.execute("""UPDATE posts SET site=?,source=?,query=?,title=?,description=?,post_date=COALESCE(?,post_date),
                          last_seen=?,sev=?,findings=?,extra=? WHERE link=?""",
                       (rec["site"], rec["source"], rec["query"], rec["title"], rec["description"], rec["post_date"],
                        rec["last_seen"], rec["sev"], rec["findings"], rec["extra"], rec["link"]))
            content_updated += 1
            changed = True
        if rec.get("first_seen") and (not first or _s(rec["first_seen"]) < first):
            db.execute("UPDATE posts SET first_seen=? WHERE link=?", (rec["first_seen"], rec["link"]))
        if not changed:
            same += 1
    import measure
    m_added, _ = measure.import_all(db, data.get("measures"))
    db.commit()
    # 파일에 없는(이 컴퓨터에서 따로 점검해 찾은) 신규 글 — 가져오기로는 처리 상태가 생기지 않는다
    file_links = {str(p.get("link", "")) for p in data["posts"] if isinstance(p, dict)}
    local_new = sum(1 for (lk,) in db.execute(
        "SELECT link FROM posts WHERE COALESCE(review,'')='' AND sev IN ('danger','warn') AND COALESCE(demo,0)=0")
        if lk not in file_links)
    parts = [f"새 판매글 {added}건 추가", f"처리 상태 {status_changed}건 갱신"]
    if m_added:
        parts.append(f"사진 측정 기록 {m_added}건 추가")
    if l_added:
        parts.append(f"처리 이력 {l_added}건 추가")
    if kept_local:
        parts.append(f"이 컴퓨터에서 더 나중에 바꾼 처리 상태 {kept_local}건은 그대로 둠")
    if content_updated:
        parts.append(f"판정 {content_updated}건 최신으로 갱신")
    if skipped:
        parts.append(f"형식이 맞지 않는 {skipped}건 건너뜀")
    if demo_removed:
        parts.append(f"예시 데이터 {demo_removed}건 지움")
    if local_new:
        parts.append(f"※ 파일에 없는 이 컴퓨터만의 신규 글 {local_new}건은 그대로 신규로 남음(이 컴퓨터에서 따로 점검해 찾은 글)")
    who = data.get("exporter") or data.get("app") or ""
    return {"ok": True, "added": added, "status_changed": status_changed, "content_updated": content_updated,
            "same": same, "skipped": skipped, "kept_local": kept_local, "demo_removed": demo_removed, "local_new": local_new, "measures_added": m_added,
            "message": f"{who + '의 ' if who else ''}처리 기록({data.get('exported_at', '')})을 가져왔습니다: " + " · ".join(parts)}
