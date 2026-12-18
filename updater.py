"""기준표 원격 업데이트 + 법령 개정 알림.

1) 기준표(rules.json) 업데이트
   GitHub 저장소의 rules.json 을 읽어, 앱이 쓰는 것보다 version 이 높고 형식이 맞으면
   DATA/rules-update.json 으로 저장하고 바로 바꿔 쓴다. 잘못된 파일은 무시한다.
   → 법령이 바뀌면 GitHub의 rules.json 한 파일만 고쳐 version 을 올리면 모든 앱에 퍼진다.

2) 법령 개정 알림
   국가법령정보센터 Open API(lawSearch.do)로 수산자원관리법·시행령의 최신 공포일자를 확인한다.
   기준표가 반영한 공포일자(rules.json 의 law_checked)보다 새 개정이 있으면 알림을 띄운다.
   사용자가 [확인함]을 누르면 그 개정은 다시 알리지 않는다.
   Open API 는 law.go.kr(open.law.go.kr)에서 사용 신청한 ID(OC, 이메일 @ 앞부분)가 있어야 동작한다.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import analyzer
from paths import DATA, VERSION

STATE_PATH = DATA / "update_state.json"
WATCH_LAWS = ["수산자원관리법", "수산자원관리법 시행령"]
DEFAULT_RULES_URLS = [
    "https://raw.githubusercontent.com/jordan23-dz/fishwatch/main/rules.json",
    "https://raw.githubusercontent.com/jordan23-dz/fishwatch/main/fishwatch/rules.json",
]
LAW_API = "https://www.law.go.kr/DRF/lawSearch.do"
CHECK_EVERY = timedelta(hours=12)
_lock = threading.Lock()


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def _get(url: str, timeout: float = 10) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"FishWatch/{VERSION}", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(5_000_000)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _due(st: dict, key: str) -> bool:
    last = st.get(key, {}).get("checked")
    try:
        return not last or datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M:%S") >= CHECK_EVERY
    except ValueError:
        return True


# ---------------- 1) 기준표 ----------------

def rules_urls(ucfg: dict) -> list[str]:
    u = (ucfg.get("rules_url") or "").strip()
    return [u] if u else DEFAULT_RULES_URLS


def check_rules(ucfg: dict, st: dict, log=print) -> dict:
    res = {"checked": _now(), "ok": False}
    errs = []
    for url in rules_urls(ucfg):
        try:
            d = json.loads(_get(url).decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            errs.append(f"{url.split('/main/')[-1]}: {type(e).__name__}")
            continue
        bad = analyzer.valid_rules(d)
        if bad:
            errs.append(f"형식 오류({bad})")
            continue
        res.update(ok=True, url=url, remote_version=d.get("version"))
        cur = analyzer.rules_info()["version"]
        if analyzer.rules_version(d) > analyzer.rules_version({"version": cur}):
            tmp = analyzer.UPDATE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, analyzer.UPDATE_PATH)
            analyzer.reload_rules(d, "update")
            res["updated"] = f"{cur} → {d.get('version')}"
            log(f"[기준표] 새 기준표를 받았습니다: {cur} → {d.get('version')} ({d.get('source', '')})")
        break
    if not res["ok"]:
        res["error"] = "; ".join(errs)[:300] or "확인 실패"
    st["rules"] = res
    return res


# ---------------- 2) 법령 개정 ----------------

def _find_law(obj, name: str):
    """lawSearch.do JSON 응답 안에서 법령명한글이 정확히 같은 항목을 찾는다."""
    if isinstance(obj, dict):
        if str(obj.get("법령명한글", "")).strip() == name:
            return obj
        for v in obj.values():
            r = _find_law(v, name)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_law(v, name)
            if r:
                return r
    return None


def law_latest(oc: str, name: str) -> dict:
    q = urllib.parse.urlencode({"OC": oc, "target": "law", "type": "JSON", "query": name, "display": 20})
    raw = _get(f"{LAW_API}?{q}", timeout=15).decode("utf-8", "replace")
    try:
        data = json.loads(raw)
    except ValueError:
        raise RuntimeError("법령정보센터 응답이 JSON이 아닙니다(사용 신청 ID·승인 상태를 확인하세요)") from None
    it = _find_law(data, name)
    if not it:
        raise RuntimeError(f"'{name}'을(를) 찾지 못했습니다")
    link = str(it.get("법령상세링크", ""))
    return {"name": name, "promulgated": str(it.get("공포일자", "")).strip(), "enforced": str(it.get("시행일자", "")).strip(),
            "number": str(it.get("공포번호", "")).strip(), "kind": str(it.get("제개정구분명", "")).strip(),
            "link": ("https://www.law.go.kr" + link) if link.startswith("/") else link}


def check_laws(ucfg: dict, st: dict, log=print) -> dict:
    oc = (ucfg.get("law_oc") or "").strip()
    res = {"checked": _now(), "laws": {}, "errors": []}
    if not oc:
        res["errors"].append("법령정보센터 Open API ID(OC)가 없어 개정 확인을 하지 않았습니다.")
        st["laws"] = res
        return res
    base = analyzer.rules_info()["law_checked"]
    ack = st.setdefault("law_ack", {})
    for name in WATCH_LAWS:
        try:
            info = law_latest(oc, name)
        except Exception as e:  # noqa: BLE001
            res["errors"].append(f"{name}: {e}")
            continue
        known = max(base.get(name, ""), ack.get(name, ""))
        if not known:                       # 처음 확인한 법령은 지금 개정을 기준으로 삼는다
            ack[name] = info["promulgated"]
            known = info["promulgated"]
        info["baseline"] = known
        info["changed"] = bool(info["promulgated"]) and info["promulgated"] > known
        if info["changed"]:
            log(f"[법령] {name}이(가) {fmt_date(info['promulgated'])} 개정되었습니다. 기준표 확인이 필요합니다.")
        res["laws"][name] = info
    st["laws"] = res
    return res


def acknowledge(name: str) -> dict:
    with _lock:
        st = load_state()
        info = st.get("laws", {}).get("laws", {}).get(name)
        if info:
            st.setdefault("law_ack", {})[name] = info.get("promulgated", "")
            info["changed"] = False
            info["baseline"] = info.get("promulgated", "")
            save_state(st)
        return status(st)


def fmt_date(s: str) -> str:
    s = str(s or "")
    return f"{s[:4]}.{int(s[4:6])}.{int(s[6:8])}." if len(s) == 8 and s.isdigit() else s


# ---------------- 함께 ----------------

def check_all(cfg: dict, force: bool = False, log=print) -> dict:
    """점검 전·앱 시작 때 부른다. 12시간에 한 번만 실제로 확인한다(force면 바로). 실패해도 점검은 계속된다."""
    ucfg = cfg.get("update", {})
    with _lock:
        st = load_state()
        try:
            if ucfg.get("auto_rules", True) and (force or _due(st, "rules")):
                check_rules(ucfg, st, log)
            if ucfg.get("law_check", True) and (force or _due(st, "laws")):
                check_laws(ucfg, st, log)
        except Exception as e:  # noqa: BLE001
            log(f"[업데이트] 확인 중 오류: {e}")
        save_state(st)
        return status(st)


def status(st: dict | None = None) -> dict:
    st = st if st is not None else load_state()
    laws = st.get("laws", {})
    alerts = [v for v in laws.get("laws", {}).values() if v.get("changed")]
    return {"rules": analyzer.rules_info(), "rules_check": st.get("rules", {}), "laws": laws, "alerts": alerts}
