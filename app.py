"""FishWatch 앱. 내 컴퓨터에서만 열리는 화면(http://127.0.0.1:8765)을 띄운다.

더블클릭: Windows는 FishWatch.bat, macOS는 FishWatch.command
"""
from __future__ import annotations

import json
import sys
import threading
import time
import traceback
import webbrowser
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

if sys.version_info < (3, 11):
    input("Python 3.11 이상이 필요합니다. python.org 에서 설치 후 다시 실행하세요. [Enter]")
    sys.exit(1)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from paths import DATA, EXE_DIR, FROZEN, RES, VERSION, downloads_dir, save_copy, warm_up  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
from analyzer import RULES, analyze  # noqa: E402
from collector import judge_basis  # noqa: E402
from collector import NaverSearch  # noqa: E402
from pipeline import STATUSES, cleanup_posts, load_config, open_db, review_filter, run_once, save_config  # noqa: E402

PORT = 8765
STATE = {"running": False, "log": [], "last": None, "error": None, "progress": None}
LOCK = threading.Lock()


def log(msg: str) -> None:
    STATE["log"].append(f"{datetime.now().strftime('%H:%M:%S')}  {msg}")
    STATE["log"] = STATE["log"][-200:]


def start_run(mock: bool) -> bool:
    with LOCK:
        if STATE["running"]:
            return False
        STATE.update(running=True, log=[], error=None, progress=None)

    def work():
        try:
            def progress(done, total, cand):
                STATE["progress"] = {"done": done, "total": total, "candidates": cand}
            STATE["last"] = run_once(load_config(), mock=mock, log=log, progress=progress)
        except PermissionError as e:
            STATE["error"] = ("파일 접근이 거부되었습니다. 백신(V3·알약·Windows 보안)이 FishWatch.exe를 검사하며 잠근 경우가 많습니다. "
                              "백신 예외에 FishWatch.exe를 추가하고 앱을 다시 실행하세요. (" + str(e) + ")")
            log("오류: " + STATE["error"])
            traceback.print_exc()
        except Exception as e:  # 화면에 그대로 보여 준다
            STATE["error"] = str(e)
            log(f"오류: {e}")
            if not isinstance(e, ValueError):
                traceback.print_exc()
        finally:
            STATE["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return True


def scheduler() -> None:
    """앱이 켜져 있는 동안 설정한 시각에 하루 한 번 자동 점검."""
    last_day = None
    while True:
        try:
            a = load_config().get("app", {})
            now = datetime.now()
            if a.get("auto_run") and now.strftime("%H:%M") == a.get("run_time", "08:47") and last_day != now.date():
                last_day = now.date()
                log("예약 시각이 되어 자동 점검을 시작합니다.")
                start_run(False)
        except Exception:
            traceback.print_exc()
        time.sleep(20)


def masked(cfg: dict) -> dict:
    c = json.loads(json.dumps(cfg))
    s = c["naver"].get("client_secret", "")
    c["naver"]["client_secret"] = ""
    c["naver"]["has_secret"] = bool(s)
    return c


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def _local_only(self) -> bool:
        # 다른 사이트가 이 앱으로 요청을 보내지 못하게 막는다
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        ok = host in ("127.0.0.1", "localhost") and (origin is None or urlparse(origin).hostname in ("127.0.0.1", "localhost"))
        if not ok:
            self._json({"error": "forbidden"}, 403)
        return ok

    def do_GET(self):
        try:
            self._get()
        except Exception as e:  # 한 요청이 실패해도 빈 응답 대신 오류를 돌려준다
            traceback.print_exc()
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        try:
            self._post()
        except Exception as e:
            traceback.print_exc()
            self._json({"error": str(e)}, 500)

    def _get(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            b = (RES / "ui" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/api/state":
            db = open_db(load_config())
            runs = [dict(zip([c[0] for c in db.execute("SELECT * FROM runs LIMIT 0").description], r))
                    for r in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 10")]
            totals = dict(db.execute("SELECT sev, COUNT(*) FROM posts GROUP BY sev").fetchall())
            open_cnt = db.execute("SELECT COUNT(*) FROM posts WHERE sev IN ('danger','warn') AND COALESCE(review,'')=''").fetchone()[0]
            db.close()
            self._json({"running": STATE["running"], "log": STATE["log"], "error": STATE["error"], "progress": STATE["progress"],
                        "runs": runs, "totals": totals, "open": open_cnt, "config": masked(load_config()),
                        "today": date.today().isoformat(), "version": VERSION, "data_dir": str(DATA),
                        "frozen": FROZEN, "windows": os.name == "nt", "mac": sys.platform == "darwin"})
        elif u.path == "/api/posts":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            sql, args = "SELECT * FROM posts WHERE 1=1", []
            if q.get("sev"):
                sql += " AND sev=?"; args.append(q["sev"])
            else:
                sql += " AND sev IN ('danger','warn')"
            if q.get("site"):
                sql += " AND site=?"; args.append(q["site"])
            rs, ra = review_filter(q.get("review"))
            sql += rs; args += ra
            db = open_db(load_config())
            total = db.execute(sql.replace("SELECT *", "SELECT COUNT(*)", 1), args).fetchone()[0]
            limit = max(1, min(int(q.get("limit") or 500), 5000))
            offset = max(0, int(q.get("offset") or 0))
            sql += f" ORDER BY CASE sev WHEN 'danger' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, first_seen DESC, link LIMIT {limit} OFFSET {offset}"
            cols = [c[0] for c in db.execute("SELECT * FROM posts LIMIT 0").description]
            rows = [dict(zip(cols, r)) for r in db.execute(sql, args)]
            sites = [r[0] for r in db.execute("SELECT DISTINCT site FROM posts ORDER BY site")]
            import measure
            msum = measure.summaries(db, [r["link"] for r in rows])
            db.close()
            for r in rows:
                r["measure"] = msum.get(r["link"])
                r["findings"] = json.loads(r["findings"] or "[]")
                r["extra"] = json.loads(r["extra"] or "{}")
            self._json({"posts": rows, "sites": sites, "total": total, "offset": offset})
        elif u.path == "/api/update":
            import updater
            self._json(updater.status())
        elif u.path == "/api/stats":
            self._json(dash_stats())
        elif u.path == "/api/rules":
            self._json(RULES)
        elif u.path == "/api/measures":
            import measure
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            db = open_db(load_config())
            try:
                self._json({"measures": measure.list_for(db, q.get("link", ""))})
            finally:
                db.close()
        else:
            self._json({"error": "not found"}, 404)

    def _post(self):
        if not self._local_only():
            return
        u = urlparse(self.path)
        body = self._body()
        if u.path == "/api/run":
            ok = start_run(bool(body.get("mock")))
            self._json({"started": ok, "message": None if ok else "이미 점검이 진행 중입니다."})
        elif u.path == "/api/config":
            cfg = load_config()
            secret_before = cfg["naver"].get("client_secret", "")
            for sec, vals in body.items():
                if sec in cfg and isinstance(vals, dict):
                    cfg[sec].update({k: v for k, v in vals.items() if k != "has_secret"})
            if not body.get("naver", {}).get("client_secret"):
                cfg["naver"]["client_secret"] = secret_before  # 빈칸이면 기존 값 유지
            save_config(cfg)
            if not STATE["running"]:
                db = open_db(cfg)
                cleanup_posts(db, cfg["collect"], log)
                db.close()
            self._json({"saved": True, "config": masked(cfg)})
        elif u.path == "/api/export-data":
            self._json(export_data_file(str(body.get("exporter", "")).strip()[:40]))
        elif u.path == "/api/import-data":
            import datashare
            db = open_db(load_config())
            try:
                r = datashare.import_data(db, body.get("data"))
            except ValueError as e:
                r = {"ok": False, "message": str(e)}
            finally:
                db.close()
            self._json(r)
        elif u.path == "/api/update-check":
            import updater
            self._json(updater.check_all(load_config(), force=True, log=log))
        elif u.path == "/api/law-ack":
            import updater
            self._json(updater.acknowledge(body.get("name", "")))
        elif u.path == "/api/measure":
            import measure
            db = open_db(load_config())
            try:
                self._json({"ok": True, "measure": measure.save(db, body)})
            except ValueError as e:
                self._json({"ok": False, "message": str(e)})
            finally:
                db.close()
        elif u.path == "/api/measure-delete":
            import measure
            db = open_db(load_config())
            try:
                self._json({"ok": measure.delete(db, str(body.get("uid", "")))})
            finally:
                db.close()
        elif u.path == "/api/measure-image":
            self._json(save_measure_image(body))
        elif u.path == "/api/review":
            db = open_db(load_config())
            rv = body.get("review", "") or ""
            if rv and rv not in STATUSES:
                self._json({"ok": False, "error": f"알 수 없는 처리 상태: {rv}"}, 400)
                db.close()
                return
            db.execute("UPDATE posts SET review=?, review_at=? WHERE link=?",
                       (rv, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), body.get("link")))
            db.commit(); db.close()
            self._json({"ok": True})
        elif u.path == "/api/testkey":
            # 화면에 입력 중인 값으로 시험. Secret 칸이 비어 있으면 저장된 값 사용
            n = load_config()["naver"]
            cid = (body.get("client_id") or n.get("client_id") or "").strip()
            sec = (body.get("client_secret") or n.get("client_secret") or "").strip()
            if not cid or not sec:
                self._json({"ok": False, "message": "Client ID와 Client Secret을 입력하세요."})
            else:
                self._json(NaverSearch(cid, sec, body.get("provider") or n.get("provider", "hub")).test())
        elif u.path == "/api/open-folder":
            target = DATA / "reports" if body.get("which") == "reports" else DATA
            target.mkdir(parents=True, exist_ok=True)
            open_folder(target)
            self._json({"ok": True, "path": str(target)})
        elif u.path == "/api/quit":
            self._json({"ok": True})
            log("앱을 종료합니다.")
            threading.Timer(0.5, lambda: os._exit(0)).start()
        elif u.path == "/api/open-report":
            # 가장 최근 점검의 엑셀 보고서를 연다 (엑셀이 없으면 기본 프로그램)
            db = open_db(load_config())
            row = db.execute("SELECT xlsx FROM runs WHERE xlsx IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
            db.close()
            p = Path(row[0]) if row and row[0] else None
            if not p or not p.exists():
                self._json({"ok": False, "message": "엑셀 보고서가 아직 없습니다. 점검을 한 번 실행하면 만들어집니다."})
            else:
                try:
                    d = save_copy(p)
                except OSError as e:
                    self._json({"ok": False, "message": f"다운로드 폴더에 저장하지 못했습니다: {e}"})
                    return
                open_folder(d)
                self._json({"ok": True, "message": f"다운로드 폴더에 저장하고 엽니다: {d.name}  ({d.parent})", "path": str(d)})
        elif u.path == "/api/export-xlsx":
            self._json(export_list(body))
        elif u.path == "/api/os-schedule":
            self._json(os_schedule(bool(body.get("enable")), body.get("time") or "08:47"))
        elif u.path == "/api/analyze":
            d = date.fromisoformat(body.get("date") or date.today().isoformat())
            posts = [p.strip() for p in (body.get("text") or "").split("\n---\n") if p.strip()]
            self._json([analyze(p, d, body.get("region") or None) for p in posts])
        else:
            self._json({"error": "not found"}, 404)


def dash_stats() -> dict:
    """점검 현황 그래프용 집계: 요약 숫자, 플랫폼별·어종별 건수, 최근 30일 일별 신규."""
    from datetime import timedelta
    from collector import active_sites
    cfg = load_config()
    db = open_db(cfg)
    # 실제 점검 결과가 있으면 예시 데이터는 빼고 센다
    real = db.execute("SELECT COUNT(*) FROM posts WHERE COALESCE(demo,0)=0").fetchone()[0]
    base = "sev IN ('danger','warn')" + (" AND COALESCE(demo,0)=0" if real else "")
    one = lambda sql, *a: db.execute(f"SELECT COUNT(*) FROM posts WHERE {base} {sql}", a).fetchone()[0]
    today = date.today()
    week = (today - timedelta(days=6)).isoformat()
    kpi = {"total": one(""), "open": one("AND COALESCE(review,'')=''"),
           "open_danger": one("AND sev='danger' AND COALESCE(review,'')=''"),
           "new7": one("AND substr(first_seen,1,10)>=?", week),
           "active": one("AND review IN ('검토중','차단요청','보류')"), "blocked": one("AND review='차단완료'"),
           "referred": one("AND review='수사의뢰'"), "done": one("AND review IN ('차단완료','오탐','확인완료')")}
    # 플랫폼: 점검 대상으로 켜 둔 곳은 0건이어도 모두 보여 준다
    ccfg = cfg.get("collect", {})
    names = []
    src = ccfg.get("sources", ["cafearticle", "blog", "webkr"])
    if "cafearticle" in src:
        names.append("네이버 카페")
    if "blog" in src:
        names.append("네이버 블로그")
    if "webkr" in src:
        names += [x["name"] for x in active_sites(ccfg)]
    counts = dict(db.execute(f"SELECT site, COUNT(*) FROM posts WHERE {base} GROUP BY site").fetchall())
    for n in counts:
        if n and n not in names:
            names.append(n)
    sites = sorted(({"name": n, "n": counts.get(n, 0)} for n in names), key=lambda x: -x["n"])
    # 어종별: 위반 의심·확인 필요로 걸린 어종
    species: dict[str, int] = {}
    for (f,) in db.execute(f"SELECT findings FROM posts WHERE {base}"):
        seen = set()
        for x in json.loads(f or "[]"):
            if x.get("sev") in ("danger", "warn") and x.get("name") and x["name"] not in seen:
                seen.add(x["name"])
                species[x["name"]] = species.get(x["name"], 0) + 1
    for r in RULES:   # 기준표의 모든 어종 (0건인 어종은 화면에서 '0건 어종 보기'로 펼친다)
        species.setdefault(r["n"], 0)
    order = {r["n"]: i for i, r in enumerate(RULES)}
    species_l = sorted(({"name": k, "n": v} for k, v in species.items()), key=lambda x: (-x["n"], order.get(x["name"], 999)))
    # 최근 30일 일별 신규 (최초 발견일 기준)
    start = today - timedelta(days=29)
    per = dict(db.execute(f"SELECT substr(first_seen,1,10) d, COUNT(*) FROM posts WHERE {base} AND d>=? GROUP BY d",
                          (start.isoformat(),)).fetchall())
    days = [{"d": (start + timedelta(days=i)).isoformat(), "n": per.get((start + timedelta(days=i)).isoformat(), 0)}
            for i in range(30)]
    sev = dict(db.execute(f"SELECT sev, COUNT(*) FROM posts WHERE {base} GROUP BY sev").fetchall())
    db.close()
    return {"kpi": kpi, "sites": sites, "species": species_l, "days": days, "sev": sev, "demo_only": not real}


def export_data_file(exporter: str = "") -> dict:
    """처리 기록 파일(.fwdata)을 다운로드 폴더에 만든다."""
    import datashare
    db = open_db(load_config())
    data = datashare.export_data(db, exporter)
    db.close()
    if not data["count"]:
        return {"ok": False, "message": "내보낼 판매글이 없습니다(예시 데이터는 빼고 내보냅니다)."}
    out = DATA / "reports" / f"FishWatch-처리기록-{datetime.now().strftime('%Y%m%d-%H%M')}.fwdata"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    try:
        out = save_copy(out)
    except OSError as e:
        return {"ok": False, "message": f"다운로드 폴더에 저장하지 못했습니다: {e}"}
    reveal(out)
    return {"ok": True, "count": data["count"], "path": str(out),
            "message": f"판매글 {data['count']:,}건의 처리 기록을 다운로드 폴더에 저장했습니다: {out.name}"}


def reveal(path: Path) -> None:
    """탐색기(파인더)에서 파일을 선택한 채로 폴더를 연다."""
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
    except OSError:
        pass


def open_folder(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606 - 탐색기로 폴더 열기
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


SEV_KO = {"danger": "위반 의심", "warn": "확인 필요", "info": "참고", "ok": "기준 내"}


def export_list(q: dict) -> dict:
    """지금 화면의 필터(등급·사이트·검토 상태)대로 목록 전체를 엑셀로 저장하고 연다. 검토 표시도 함께 담는다."""
    from xlsx import write_xlsx
    sql, args = "SELECT * FROM posts WHERE 1=1", []
    if q.get("sev"):
        sql += " AND sev=?"; args.append(q["sev"])
    else:
        sql += " AND sev IN ('danger','warn')"
    if q.get("site"):
        sql += " AND site=?"; args.append(q["site"])
    rs, ra = review_filter(q.get("review"))
    sql += rs; args += ra
    sql += " ORDER BY CASE sev WHEN 'danger' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, first_seen DESC"
    db = open_db(load_config())
    cols = [c[0] for c in db.execute("SELECT * FROM posts LIMIT 0").description]
    posts = [dict(zip(cols, r)) for r in db.execute(sql, args)]
    import measure
    msum = measure.summaries(db, [p["link"] for p in posts])
    db.close()
    rows = []
    for p in posts:
        f = json.loads(p.get("findings") or "[]")
        bad = [x for x in f if x.get("sev") in ("danger", "warn")] or f
        ex = json.loads(p.get("extra") or "{}")
        rows.append([SEV_KO.get(p["sev"], p["sev"]), p.get("review") or "신규", p["site"], p["title"], p["link"], p.get("post_date") or "",
                     judge_basis(p.get("post_date"), ex),
                     ", ".join(x["name"] for x in bad),
                     " / ".join(i["txt"] for x in bad for i in x["items"] if i["sev"] in ("danger", "warn")),
                     p.get("query") or "", p.get("first_seen") or "", p.get("last_seen") or "",
                     (msum[p["link"]]["text"] + (f" (측정 {msum[p['link']]['count']}회)" if msum[p["link"]]["count"] > 1 else "")) if p["link"] in msum else ""])
    out = DATA / "reports" / f"FishWatch-목록-{datetime.now().strftime('%Y%m%d-%H%M%S')}.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_xlsx(out, [{"name": "판매글 목록", "rows": rows, "link_col": 4, "sev_col": 0,
                      "headers": ["등급", "처리 상태", "사이트", "제목", "링크", "작성일", "금어기 판정 기준일", "어종", "사유", "검색어", "최초 발견", "마지막 확인", "사진 측정"],
                      "widths": [10, 9, 12, 50, 40, 11, 26, 14, 60, 22, 18, 18, 48]}])
    try:
        out = save_copy(out)   # 사용자가 찾기 쉬운 '다운로드' 폴더에 둔다 (앱 보고서 폴더에도 한 부 남음)
    except OSError as e:
        return {"ok": False, "message": f"다운로드 폴더에 저장하지 못했습니다: {e}"}
    open_folder(out)
    return {"ok": True, "message": f"{len(rows)}건을 다운로드 폴더에 저장하고 엽니다: {out.name}  ({out.parent})", "path": str(out)}


def save_measure_image(body: dict) -> dict:
    """측정 표시를 그린 사진(JPEG)을 다운로드 폴더에 저장한다 (차단 요청·보고 자료용)."""
    import base64
    import re as _re
    img = body.get("image") or ""
    if not isinstance(img, str) or not img.startswith("data:image/jpeg;base64,") or len(img) > 12 * 1024 * 1024:
        return {"ok": False, "message": "사진 형식이 올바르지 않습니다."}
    try:
        data = base64.b64decode(img.split(",", 1)[1], validate=True)
    except ValueError:
        return {"ok": False, "message": "사진 데이터가 손상되었습니다."}
    name = _re.sub(r'[\\/:*?"<>|\s]+', "_", str(body.get("name") or "측정"))[:40]
    out = DATA / "reports" / f"FishWatch-사진측정-{name}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    try:
        out = save_copy(out)
    except OSError as e:
        return {"ok": False, "message": f"다운로드 폴더에 저장하지 못했습니다: {e}"}
    reveal(out)
    return {"ok": True, "message": f"표시한 사진을 다운로드 폴더에 저장했습니다: {out.name}", "path": str(out)}


def self_command(*args: str) -> list[str]:
    """이 앱을 다시 실행하는 명령 (exe면 exe, 아니면 python app.py)"""
    if FROZEN:
        return [sys.executable, *args]
    return [sys.executable, str(HERE / "app.py"), *args]


MAC_AGENT = Path.home() / "Library" / "LaunchAgents" / "kr.fishwatch.daily.plist"


def mac_schedule(enable: bool, hhmm: str) -> dict:
    """macOS: 사용자 자동 실행(launchd)에 매일 점검 등록/해제."""
    import plistlib
    try:
        if MAC_AGENT.exists():
            subprocess.run(["launchctl", "unload", str(MAC_AGENT)], capture_output=True)
        if not enable:
            MAC_AGENT.unlink(missing_ok=True)
            return {"ok": True, "message": "macOS 자동 실행에서 FishWatch 점검을 지웠습니다."}
        h, m = (int(x) for x in hhmm.split(":")[:2])
        MAC_AGENT.parent.mkdir(parents=True, exist_ok=True)
        MAC_AGENT.write_bytes(plistlib.dumps({
            "Label": "kr.fishwatch.daily",
            "ProgramArguments": self_command("--run-once"),
            "StartCalendarInterval": {"Hour": h, "Minute": m},
            "StandardOutPath": str(DATA / "run.log"),
            "StandardErrorPath": str(DATA / "run.log"),
        }))
        r = subprocess.run(["launchctl", "load", "-w", str(MAC_AGENT)], capture_output=True, text=True)
        if r.returncode != 0:
            return {"ok": False, "message": (r.stderr or r.stdout).strip() or "등록하지 못했습니다."}
        return {"ok": True, "message": f"macOS 자동 실행에 매일 {hhmm} 점검을 등록했습니다. 앱을 꺼 두어도 맥이 켜져 있고 로그인돼 있으면 실행됩니다."}
    except (OSError, ValueError) as e:
        return {"ok": False, "message": f"등록하지 못했습니다: {e}"}


def os_schedule(enable: bool, hhmm: str) -> dict:
    """Windows 작업 스케줄러 / macOS launchd에 매일 점검 등록·해제. 앱을 꺼 두어도 컴퓨터가 켜져 있으면 돈다."""
    if sys.platform == "darwin":
        return mac_schedule(enable, hhmm)
    if os.name != "nt":
        return {"ok": False, "message": "Windows·macOS에서만 쓸 수 있습니다. Linux는 schedule_unix.sh를 쓰세요."}
    try:
        if enable:
            cmd = subprocess.list2cmdline(self_command("--run-once"))
            r = subprocess.run(["schtasks", "/create", "/tn", "FishWatch", "/sc", "daily", "/st", hhmm, "/f", "/tr", cmd],
                               capture_output=True, text=True)
        else:
            r = subprocess.run(["schtasks", "/delete", "/tn", "FishWatch", "/f"], capture_output=True, text=True)
        ok = r.returncode == 0
        msg = (f"Windows 작업 스케줄러에 매일 {hhmm} 점검을 등록했습니다. 앱을 꺼 두어도 컴퓨터가 켜져 있으면 실행됩니다."
               if enable else "Windows 작업 스케줄러에서 FishWatch 점검을 지웠습니다.") if ok else (r.stderr or r.stdout).strip()
        return {"ok": ok, "message": msg}
    except OSError as e:
        return {"ok": False, "message": f"등록하지 못했습니다: {e}"}


def run_once_cli() -> None:
    """작업 스케줄러가 부르는 화면 없는 1회 점검: FishWatch.exe --run-once [--mock]"""
    try:
        s = run_once(load_config(), mock="--mock" in sys.argv)
        print(f"보고서: {s['report']}")
    except Exception as e:
        print(f"점검 실패: {e}")
        sys.exit(1)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    warm_up()
    if "--run-once" in sys.argv:
        run_once_cli()
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(f"FishWatch {VERSION} - 이 창을 닫으면 앱이 종료됩니다")
        except Exception:
            pass
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        print(f"FishWatch가 이미 실행 중입니다. 브라우저에서 http://127.0.0.1:{PORT} 를 여세요.")
        webbrowser.open(f"http://127.0.0.1:{PORT}")
        return
    threading.Thread(target=scheduler, daemon=True).start()

    def _update_on_start():   # 앱을 켤 때 새 기준표·법령 개정 확인 (12시간에 한 번)
        try:
            import updater
            updater.check_all(load_config(), log=log)
        except Exception:  # noqa: BLE001
            pass
    if "--no-update" not in sys.argv:
        threading.Thread(target=_update_on_start, daemon=True).start()
    try:  # 앱을 켤 때 지금 기준에 맞지 않는 이전 글 정리
        cfg = load_config()
        db = open_db(cfg)
        n = cleanup_posts(db, cfg["collect"], lambda m: None)
        db.close()
        if n:
            print(f"지금 기준에 맞지 않는 이전 글 {n}건을 목록에서 정리했습니다.")
    except Exception:
        traceback.print_exc()
    url = f"http://127.0.0.1:{PORT}"
    print(f"FishWatch {VERSION} 실행 중: {url}\n데이터 폴더: {DATA}\n이 창을 닫으면 앱이 종료됩니다.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
