"""Public SEC endpoints only. Do not log request headers or raw network exceptions."""

import json
import os
import re
import threading
import time
from decimal import Decimal
from urllib.error import HTTPError
from urllib.request import Request, urlopen

_lock = threading.Lock()
_next = 0.0


def contact():
    email = os.getenv("SEC_CONTACT_EMAIL", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email):
        raise ValueError("SEC_CONTACT_EMAIL에 연락 이메일을 설정하고 서버를 재시작하세요.")
    return email


def _get(url):
    global _next
    req = Request(
        url, headers={"User-Agent": "Finiy/1.0 " + contact(), "Accept": "application/json"}
    )
    with _lock:
        time.sleep(max(0, _next - time.monotonic()))
        _next = time.monotonic() + 0.36
        try:
            with urlopen(req, timeout=30) as response:
                return json.load(response, parse_float=Decimal)
        except HTTPError as e:
            raise ValueError(f"SEC 응답 오류 HTTP {e.code}. 잠시 후 다시 시도하세요.") from None
        except (OSError, ValueError):
            raise ValueError("SEC 연결 또는 응답 확인에 실패했습니다.") from None


def fetch(ticker):
    mapping = _get("https://www.sec.gov/files/company_tickers.json")
    match = next((r for r in mapping.values() if r["ticker"] == ticker.replace(".", "-")), None)
    if not match:
        raise ValueError("SEC에서 티커를 찾지 못했습니다.")
    cik = str(int(match["cik_str"])).zfill(10)
    meta = _get(f"https://data.sec.gov/submissions/CIK{cik}.json")
    if str(meta["cik"]).zfill(10) != cik or ticker.replace(".", "-") not in meta.get("tickers", []):
        raise ValueError("기업 식별 정보를 확인할 수 없습니다.")
    sic = int(meta.get("sic") or 0)
    if (
        not sic
        or 6000 <= sic < 6500
        or 6700 <= sic <= 6799
        or meta.get("entityType") in ("investment", "fund")
    ):
        raise ValueError("일반 사업회사만 지원합니다. 금융·보험·펀드·리츠 또는 분류 불명입니다.")
    recent = meta["filings"]["recent"]
    for part in sorted(meta["filings"].get("files", []), key=lambda x: x["filingTo"], reverse=True):
        if recent["form"].count("10-K") >= 6:
            break
        name = part["name"]
        if not re.fullmatch(rf"CIK{cik}-submissions-\d+\.json", name):
            raise ValueError("SEC 공시 이력 파일명을 확인할 수 없습니다.")
        older = _get(f"https://data.sec.gov/submissions/{name}")
        for key in ("form", "reportDate", "filingDate", "accessionNumber", "primaryDocument"):
            recent[key].extend(older[key])
    facts = _get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    if int(facts["cik"]) != int(cik):
        raise ValueError("공시 기업이 일치하지 않습니다.")
    return meta, facts
