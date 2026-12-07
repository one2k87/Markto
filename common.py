# -*- coding: utf-8 -*-
"""마크토 공용 유틸 — 설정 로드 · WP REST 수집 · LLM(Gemini) · 텔레그램 · 상태 파일.

다른 SolvUp 레포(Scripto/Picto/Casto)와 코드를 공유하지 않는다. 레포가 다르므로
'구조만 가져오고 코드는 각자 둔다'가 원칙이다(기획 브리프 4장). 의존성은 requests·Pillow뿐.
"""
import json
import os
import re
import time
import html as _html
from datetime import datetime, timezone, timedelta

import requests

KST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.abspath(__file__))


# ── 설정 ────────────────────────────────────────────────────────────────
def cfg(path=None):
    with open(path or os.path.join(ROOT, "markto.json"), encoding="utf-8") as f:
        return json.load(f)


def site_on(site, channel=None):
    """이 사이트가 해당 채널에서 켜져 있는가. `channels` 블록이 `enabled` 보다 우선한다.

    채널을 쪼개는 이유(2026-10-14 실측): 원더랜드는 **핀터레스트 소유권 미확인**으로
    핀을 못 올린다(9/8 사용자 결정). 그런데 스레드는 소유권 요건이 아예 없어 지금
    바로 올릴 수 있다. 사이트 하나에 enabled 플래그 하나뿐이라 이 둘이 묶여 있었고,
    그 결과 **애드센스 심사 대상인 원더랜드가 모든 유입 경로에서 빠져 있었다.**

    channel=None(수집 단계)은 '어느 한 채널이라도 켜져 있으면 켜짐'으로 본다 —
    수집은 채널을 모른 채 돌기 때문이다. 채널별 차단은 각 게시 경로에서 한다.
    """
    ch = site.get("channels") or {}
    if channel:
        if channel in ch:
            return bool(ch[channel])
        return bool(site.get("enabled"))
    if ch:
        return bool(site.get("enabled")) or any(bool(v) for v in ch.values())
    return bool(site.get("enabled"))


def sites(c=None, only_enabled=True, channel=None):
    """대상 사이트 목록. channel 을 주면 그 채널 기준으로 걸러낸다."""
    c = c or cfg()
    if not only_enabled:
        return list(c["sites"])
    return [s for s in c["sites"] if site_on(s, channel)]


def site_by_key(key, c=None):
    for s in (c or cfg())["sites"]:
        if s["key"] == key:
            return s
    raise KeyError(f"markto.json에 사이트 '{key}'가 없습니다")


def now_kst():
    return datetime.now(KST)


def today_kst():
    return now_kst().strftime("%Y-%m-%d")


# ── 상태 파일 (data/*.json) ─────────────────────────────────────────────
def data_path(name):
    return os.path.join(ROOT, "data", name)


def load_json(name, default):
    p = data_path(name)
    if not os.path.exists(p):
        return default
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, ValueError):
        # 상태 파일이 깨졌다고 파이프라인을 세우지 않는다. 다만 조용히 넘기면
        # '핀 기록 소실 → 같은 글 재게시(스팸 판정)'로 이어지므로 반드시 알린다.
        print(f"[data] {name} 파싱 실패 — 기본값으로 진행하지만 기록이 유실됐을 수 있습니다")
        return default


def save_json(name, obj):
    p = data_path(name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)   # 쓰다 죽어도 원본이 남도록 원자적 교체


# ── 워드프레스 REST 수집 ────────────────────────────────────────────────
def strip_html(s):
    """WP가 주는 rendered 필드에서 태그·엔티티·공백을 정리한다."""
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = _html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def wp_posts(site, per_page=50, pages=4, timeout=30):
    """공개 WP REST에서 글 목록을 가져온다(인증 불필요 = 자격증명을 다루지 않는다).

    반환: [{id, title, url, excerpt, date, categories}] — 최신순.
    사이트가 죽어 있으면 빈 목록을 돌려주고 호출부가 판단하게 한다(예외로 액션을 붉히지 않는다).
    """
    out, seen = [], set()
    for page in range(1, pages + 1):
        url = f"{site['api']}/posts"
        params = {"per_page": per_page, "page": page, "_fields": "id,link,title,excerpt,date,categories,status"}
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": "markto/1.0 (+https://pickdam.com)"})
        except requests.RequestException as e:
            print(f"[wp] {site['key']} 요청 실패: {e}")
            break
        if r.status_code == 400:
            break              # page 범위를 넘어서면 400 — 정상 종료 조건
        if r.status_code != 200:
            print(f"[wp] {site['key']} HTTP {r.status_code} — 수집 중단")
            break
        try:
            items = r.json()
        except ValueError:
            print(f"[wp] {site['key']} JSON 아님 — 수집 중단")
            break
        if not items:
            break
        for it in items:
            pid = it.get("id")
            if pid in seen:
                continue
            seen.add(pid)
            out.append({
                "id": pid,
                "site": site["key"],
                "title": strip_html((it.get("title") or {}).get("rendered", "")),
                "url": it.get("link", ""),
                "excerpt": strip_html((it.get("excerpt") or {}).get("rendered", "")),
                "date": it.get("date", ""),
                "categories": it.get("categories", []),
            })
        if len(items) < per_page:
            break
    return out


def page_meta(url, timeout=20):
    """글 주소를 **한 번만** 받아서 생사와 SEO 문구를 동시에 얻는다.

    반환: {"ok", "status", "title", "desc"}

    왜 HTML을 보나(2026-09-16 픽토 통보). 핀 문구의 원천을 **요약(excerpt)에서
    Rank Math 값으로** 바꾼다. 요약은 본문 첫 문단이라 "2026년 9월 기준 평대 정수기…"처럼
    잘린 조각이나 고지문이 그대로 들어왔다(9/14 실측). Rank Math의
    `rank_math_description`(73~91자)·`rank_math_title`(23~28자)은 답과 숫자를 앞에
    배치해 둔 값이라 핀 설명·제목에 훨씬 맞는다.

    `/wp-json/.../posts?context=edit`은 인증이 필요하지만, **라이브 HTML의
    `<title>`과 `<meta name="description">`이 같은 값**이라 인증 없이 읽을 수 있다.
    마크토는 자격증명을 다루지 않으므로 이 경로를 쓴다.

    생사 확인을 겸하는 이유: 따로 HEAD를 치면 왕복이 두 번이고, 수집과 게시 사이에
    글이 내려가는 창이 그만큼 벌어진다(#164 사고).
    """
    out = {"ok": True, "status": 0, "title": "", "desc": ""}
    try:
        r = requests.get(url, timeout=timeout, allow_redirects=True,
                         headers={"User-Agent": "markto/1.0"})
    except requests.RequestException as e:      # noqa: BLE001
        print(f"[meta] {url} 확인 실패({e}) — 통과시킵니다")
        return out                               # 네트워크 탓으로 정상 글을 막지 않는다
    out["status"] = r.status_code
    if r.status_code != 200:
        out["ok"] = False
        print(f"[meta] {url} → HTTP {r.status_code} (내려간 글로 보고 건너뜁니다)")
        return out
    h = r.text
    m = re.search(r"<title[^>]*>(.*?)</title>", h, re.S | re.I)
    if m:
        out["title"] = _html.unescape(strip_html(m.group(1))).strip()
    m = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
                  h, re.S | re.I)
    if m:
        out["desc"] = _html.unescape(strip_html(m.group(1))).strip()
    return out


def is_live(url, timeout=15):
    """글이 아직 **공개 상태인지** 확인한다. 200이 아니면 핀을 만들지 않는다.

    왜 필요한가(2026-09-15 실측). 9/14 크론이 픽담 #164로 핀을 만들어 텔레그램까지
    보냈는데, 그 글은 그 사이 비공개로 바뀌어 지금 **404**다. 수집(collect.py)은
    WP REST에서 공개 글만 받지만, **수집과 게시 사이에 글이 내려갈 수 있다.**
    죽은 링크를 가리키는 핀은 핀터레스트 계정 평판에 직접 해롭고, 지금은 API 심사
    중이라 더 위험하다.

    네트워크가 막힌 환경에서는 판단을 보류하고 True를 돌려준다 — 확인 못 했다는
    이유로 정상 글을 막으면 파이프라인이 통째로 선다.
    """
    try:
        r = requests.head(url, timeout=timeout, allow_redirects=True,
                          headers={"User-Agent": "markto/1.0"})
        if r.status_code == 405:          # HEAD를 막는 서버가 있다
            r = requests.get(url, timeout=timeout, allow_redirects=True,
                             headers={"User-Agent": "markto/1.0"})
    except requests.RequestException as e:   # noqa: BLE001
        print(f"[live] {url} 확인 실패({e}) — 통과시킵니다")
        return True
    if r.status_code != 200:
        print(f"[live] {url} → HTTP {r.status_code} (내려간 글로 보고 건너뜁니다)")
        return False
    return True


def with_utm(url, site, channel=None):
    """핀·스레드 → 사이트 유입을 애널리틱스에서 분리 측정하기 위한 UTM 부착.
    성공 지표가 '클릭·세션 유입'이므로 UTM 없이는 이 툴의 성과를 증명할 수 없다.

    channel 을 주면 `utm_source` 를 그 채널로 바꾼다. **이걸 안 해서 사고가 났다**:
    2026-10-14까지 나간 스레드 글 4건이 site["utm"] 을 그대로 써
    `utm_source=pinterest` 로 링크를 걸었다 → GA4에서 스레드 유입이 핀터레스트로
    집계된다. 비구글 유입 300 게이트를 채널별로 쪼갤 수 없게 되는 조용한 오염이다.
    """
    utm = site.get("utm")
    if not utm or not url:
        return url
    if "utm_source=" in url:
        return url
    if channel:
        utm = re.sub(r"utm_source=[^&]*", "utm_source=" + channel, utm)
    return url + ("&" if "?" in url else "?") + utm


# ── LLM (Gemini REST) ───────────────────────────────────────────────────
LLM_DEFAULT = "gemini-3.5-flash-lite"   # 2026-11-09 키 분배: 짧은 JSON이라 Lite(무료 키 우선)
LLM_FALLBACK = "gemini-3.1-flash-lite"


def _live_model(model):
    """종료된 1.x·2.x 모델명이 시크릿에 남아 있어도 현행 Lite로 치환한다."""
    m = (model or "").strip()
    return LLM_DEFAULT if (not m or m.startswith(("gemini-1", "gemini-2"))) else m


def _llm_keys(model):
    """모델 이름에 lite가 있으면 무료→유료, 아니면 유료→무료."""
    free = os.getenv("LLM_API_KEY", "").strip()
    paid = os.getenv("LLM_API_KEY_PAID", "").strip()
    out = []
    for k in ([free, paid] if "lite" in model.lower() else [paid, free]):
        if k and k not in out:
            out.append(k)
    return out


_PAID_CALLS = {"n": 0}


def _paid_cap():
    """한 실행에서 유료 키를 몇 번까지 쓸지. 0 이하면 유료 키를 아예 쓰지 않는다."""
    try:
        return int(os.getenv("LLM_PAID_MAX_CALLS", "20"))
    except ValueError:
        return 20


def llm(prompt, max_tokens=2000, temperature=0.7, retries=3, json_mode=False):
    """Gemini generateContent 단순 REST 호출. 모델마다 키를 순서대로 시도한다.

    **thinking 함정(캐스토 실측)**: Gemini 2.5 Flash는 사고 토큰이 maxOutputTokens에
    포함되어 긴 JSON이 중간에서 잘린다. thinkingBudget=0으로 사고를 끄고,
    finishReason=MAX_TOKENS면 한도를 올려 재시도한다(잘린 JSON을 조용히 넘기지 않는다).
    """
    first = _live_model(os.getenv("LLM_MODEL"))
    if not _llm_keys(first):
        raise SystemExit("LLM_API_KEY 시크릿이 없습니다")
    models = [first] + ([LLM_FALLBACK] if first != LLM_FALLBACK else [])
    base_gen = {"maxOutputTokens": max_tokens, "temperature": temperature,
                "thinkingConfig": {"thinkingBudget": 0}}
    if json_mode:
        base_gen["responseMimeType"] = "application/json"
    r = None
    paid = os.getenv("LLM_API_KEY_PAID", "").strip()
    for model in models:
        # 모델마다 설정을 **새로 복사한다.** 예전에는 하나를 돌려 써서 앞 모델에서
        # 일어난 변이(thinkingConfig 제거·maxOutputTokens 2배)가 뒤 모델까지 번졌고,
        # 호출 수가 건당 최대 12회까지 불어났다(12/04 코드리뷰 P0 #7).
        gen = dict(base_gen)
        body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for ki, key in enumerate(_llm_keys(model)):
            who = "유료" if key == paid else "무료"
            for i in range(retries):
                # 무료 키가 429 면 유료로 넘어가는데, 상한이 없으면 과금이 조용히 불어난다.
                # 검사는 **재시도 한 번마다** 한다 — 키 단위로만 보면 재시도 횟수만큼
                # 상한을 넘긴다(12/07 2차 리뷰 P1 #1).
                if paid and key == paid:
                    if _PAID_CALLS["n"] >= _paid_cap():
                        print(f"[llm] 유료 키 상한({_paid_cap()}회) 도달 — 건너뜁니다")
                        break
                    _PAID_CALLS["n"] += 1
                try:
                    r = requests.post(url, json=body, timeout=120,
                                      headers={"x-goog-api-key": key,
                                               "Content-Type": "application/json"})
                except requests.RequestException as e:
                    # 예전에는 예외 처리가 없어 일시 타임아웃 한 번에 그날 작업이
                    # 통째로 멈췄다(12/04 P0 #7). 백오프로 다시 시도한다.
                    print(f"[llm] 통신 오류 — {e} (재시도 {i + 1}/{retries})")
                    time.sleep(5 * (i + 1))
                    continue
                if r.status_code == 400 and "thinkingConfig" in gen:
                    print("[llm] 400 — thinkingConfig 제거 후 재시도")
                    gen.pop("thinkingConfig", None)
                    continue
                if r.status_code == 200:
                    try:
                        cand = r.json()["candidates"][0]
                        text = cand["content"]["parts"][0]["text"]
                        if cand.get("finishReason") == "MAX_TOKENS":
                            print(f"[llm] 출력이 한도({gen['maxOutputTokens']})에서 잘림 — 한도를 올려 재시도")
                            gen["maxOutputTokens"] = min(gen["maxOutputTokens"] * 2, 16000)
                            continue
                        if ki > 0:
                            print(f"[llm] {who} 키로 성공")
                        return text
                    except (KeyError, IndexError, TypeError, ValueError):
                        # ValueError = 200 인데 본문이 JSON 이 아닌 경우(12/07 2차 P1 #1).
                        pass
                if r.status_code in (401, 403, 404, 429):
                    print(f"[llm] {model} {who} 키 {r.status_code} — 다음 키/모델로 전환")
                    break
                time.sleep(5 * (i + 1))
    raise RuntimeError(f"LLM 호출 실패: {getattr(r, 'status_code', '?')} {getattr(r, 'text', '')[:200]}")


def llm_json(prompt, **kw):
    """JSON 응답 강제 + 코드펜스 제거 후 파싱."""
    kw.setdefault("json_mode", True)
    t = llm(prompt + "\n\n[출력] 순수 JSON만. 코드블록·설명 금지.", **kw).strip()
    if t.startswith("```"):
        t = t.split("```")[1]
        if t.startswith("json"):
            t = t[4:]
    return json.loads(t.strip())


# ── 텔레그램 (Pinterest API 승인 전 게시 경로) ──────────────────────────
def _tg():
    """토큰·chat_id를 읽어 **양끝 공백·따옴표를 떼낸다.**
    시크릿을 복사·붙여넣을 때 줄바꿈이나 따옴표가 함께 들어가는 사고가 흔하고,
    그러면 텔레그램이 chat not found / Unauthorized로 떨어진다."""
    tok = os.getenv("TELEGRAM_TOKEN", "").strip().strip('"\'')
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip().strip('"\'')
    return tok, chat


def _tg_hint(resp):
    """전송 실패의 원인을 그 자리에서 짚어준다 — 로그만 보고 고칠 수 있게."""
    t = (resp.text or "")[:300]
    if "chat not found" in t:
        print("[tg] ↳ CHAT_ID가 이 봇의 채팅이 아닙니다. 확인: "
              "https://api.telegram.org/bot<토큰>/getUpdates 를 열어 "
              "\"chat\":{\"id\":…} 값을 그대로 넣으세요"
              "(그 봇과의 채팅에서 /start 또는 아무 메시지를 먼저 보내야 나타납니다. "
              "그룹이면 -100… 으로 시작하고, 봇이 그 그룹에 초대돼 있어야 합니다).")
    elif "can't send messages to the bot" in t:
        print("[tg] ↳ CHAT_ID가 봇 자신의 ID입니다. "
              "토큰이 123456789:AA... 꼴이라 콜론 앞 숫자를 CHAT_ID로 넣기 쉬운데, "
              "그건 봇 ID고 봇은 자기 자신에게 보낼 수 없습니다. "
              "봇과의 채팅에서 아무 메시지나 보낸 뒤 getUpdates의 "
              "chat.id 값을 쓰세요 — 보통 토큰 앞 숫자와 다릅니다.")
    elif "Unauthorized" in t or "bot token" in t:
        print("[tg] ↳ TELEGRAM_TOKEN이 잘못됐습니다. @BotFather → /mybots → API Token 으로 다시 확인하세요.")
    print("[tg]", t)


def telegram_photo(path, caption=""):
    tok, chat = _tg()
    if not (tok and chat):
        print("[tg] 토큰 없음 — 전송 생략")
        return False
    with open(path, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendPhoto",
                          data={"chat_id": chat, "caption": caption[:1024]},
                          files={"photo": f}, timeout=120)
    print("[tg] sendPhoto", r.status_code)
    if r.status_code != 200:
        _tg_hint(r)
    return r.status_code == 200


def telegram_document(path, caption=""):
    """핀 원본(1000×1500)을 압축 없이 받기 위한 경로.
    sendPhoto는 텔레그램이 재압축하므로 그대로 업로드하면 화질이 떨어진다."""
    tok, chat = _tg()
    if not (tok and chat):
        return False
    with open(path, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendDocument",
                          data={"chat_id": chat, "caption": caption[:1024]},
                          files={"document": f}, timeout=120)
    print("[tg] sendDocument", r.status_code)
    return r.status_code == 200


def telegram_msg(text):
    tok, chat = _tg()
    if not (tok and chat):
        return False
    requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                  data={"chat_id": chat, "text": text[:4000]}, timeout=30)
    return True
