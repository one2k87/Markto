# -*- coding: utf-8 -*-
"""⑦ 스레드 상품 포스트 — 쿠팡 수수료(B 경로)로 가는 유일한 '사람 앞 표면'.

설계 근거(2026-10-30 F 지시 · `_Master_Context/SolvUp_수익설계_ABC.md` B1):
스레드는 팔로워 0인데도 추천 피드로 6일 122명에게 도달했다. 지금 우리 채널 중
사람이 실제로 보는 유일한 표면이고, B1(첫 주문)의 가장 짧은 길이다.

**링크는 쿠팡으로 바로 걸지 않는다.** 픽담 글로 보낸다. 이유 둘 —
  ① 글 안에 픽토가 넣은 상품 링크와 고지문이 이미 있다(이중 관리 안 함).
  ② 같은 클릭이 사이트 유입으로도 잡힌다(A1 '비구글 유입' 게이트와 한 번에).
글이 없는 제품은 `/kok/`(콕픽 모아보기)로 보낸다.

**고지 문구는 첫 줄 고정이다.** 파트너스 「내 정보 관리」 화면 실측(2026-10-30):
"등록하지 않은 채널에서 광고 활동을 하면 부정행위로 간주될 수 있으며" — 채널 등록과
고지는 같이 가는 요건이다. 문구를 줄이거나 뒤로 미루지 않는다.

제품 대장은 **픽토의 공개 저장소에서 읽는다**(README 규칙 8-5: 4개 앱 레포는 Public이라
산출물을 토큰 없이 읽을 수 있다). 픽토 폴더를 직접 참조하지 않는 이유는 공유_경계 4절 —
라인끼리 파일 경로로 묶이지 않는다.
"""
import os
import re

import requests

import common

PRODUCTS_URL = ("https://raw.githubusercontent.com/one2k87/Picto/main/data/products.json")
DISCLOSURE = ("이 게시물은 쿠팡 파트너스 활동의 일환으로, "
              "이에 따른 일정액의 수수료를 제공받습니다.")
TEXT_MAX = 500
STATE = "product_posts.json"


def products(url=None):
    """픽토 대장에서 링크가 채워진 제품만 가져온다."""
    r = requests.get(url or PRODUCTS_URL, timeout=30)
    if r.status_code != 200:
        print(f"[product] 제품 대장을 못 읽었습니다 {r.status_code} — 건너뜁니다.")
        return []
    items = (r.json() or {}).get("products") or []
    # coupang_url 이 빈 제품은 글에도 링크가 안 들어간다 — 보낼 곳이 없으므로 제외.
    return [p for p in items if isinstance(p, dict) and p.get("coupang_url") and p.get("name")]


def find_post(prod, site, posts):
    """이 제품을 다루는 픽담 글을 찾는다. match 낱말이 제목에 있으면 그 글."""
    words = [w for w in (prod.get("match") or []) if w]
    for p in posts:
        title = common.strip_html(p.get("title") or "")
        if any(w in title for w in words):
            return p
    return None


def compose(prod, link, site, desc=""):
    """고지 → 문제 한 줄 → 가격대 → 링크. 링크는 맨 끝(미리보기 카드가 거기 붙는다).

    본문은 **글의 Rank Math 설명**을 1순위로 쓴다. 제품 대장의 price_band 는 대부분
    비어 있고, 제품명만 쓰면 모든 포스트가 "OO — 기준입니다"로 똑같이 시작한다.
    2026-10-19 인사이트 실측에서 조회 46을 받은 유일한 글만 첫 줄에 숫자·고유명사가
    있었고 나머지 11편은 같은 틀로 시작해 1~5조회에 그쳤다. 같은 실수를 반복하지 않는다.
    """
    url = common.with_utm(link, site, "threads")
    head = (desc or prod.get("hook") or prod.get("note") or "").strip()
    head = common.strip_html(head)
    if not head:
        head = f"{prod['name']} — 사기 전에 따져본 기준입니다."
    band = (prod.get("price_band") or "").strip()
    body = head if not band else f"{head}\n가격대 {band}"

    room = TEXT_MAX - len(DISCLOSURE) - len(url) - 4
    if len(body) > room:
        body = body[:max(0, room - 1)].rstrip() + "…"
    return f"{DISCLOSURE}\n\n{body}\n\n{url}"


def run(limit=None):
    c = common.cfg()
    conf = (c.get("threads") or {}).get("product") or {}
    if not conf.get("enabled"):
        print("[product] markto.json 에서 꺼져 있습니다 — 건너뜁니다.")
        return 0

    site = common.site_by_key(conf.get("site", "pickdam"), c)
    if not common.site_on(site, "threads"):
        print(f"[product] {site['name']} 의 스레드 채널이 꺼져 있습니다 — 건너뜁니다.")
        return 0

    state = common.load_json(STATE, {"posts": []})
    done = {p["key"] for p in state["posts"]}
    items = [p for p in products() if p.get("key") not in done]
    if not items:
        # 전부 한 번씩 돌았으면 장부를 비우고 다시 돈다 — 제품 수가 유한하기 때문.
        if state["posts"]:
            print("[product] 제품 한 바퀴를 다 돌아 장부를 비웁니다.")
            state = {"posts": []}
            items = products()
        if not items:
            print("[product] 올릴 제품이 없습니다.")
            return 0

    posts = common.wp_posts(site, per_page=50, pages=2) or []

    # 2026-11-13 F 지시(로드맵 v4): **링크는 픽담 개별 글 URL만.** 모아보기(/kok/)로
    # 떨어뜨리지 않는다. 근거 세 가지 —
    #  ① 실측: 11/11 가습기·11/12 김치통이 /kok/ 로 나갔다(누적 3건). 모아보기에는
    #     그 제품을 사도 되는지 판단할 근거가 없어서, 눌러도 얻는 게 없다.
    #  ② 메타는 같은 랜딩으로 반복해 들어가는 링크를 스팸 신호로 본다.
    #  ③ 쿠팡 최종승인(=API 발급)이 누적 판매금액 15만 원이라, 상품 링크·고지문이
    #     이미 들어 있는 픽담 **글**로 보내는 쪽이 수수료 경로에 직접 붙는다.
    # 글이 없는 제품은 건너뛰고 다음 제품으로 간다. 건너뛴 제품은 글 요청 목록으로 남겨
    # 픽토가 글을 쓰게 한다 — 링크를 억지로 만드는 대신 글을 만드는 쪽이 옳은 해결이다.
    need_post = []

    want = limit if limit is not None else conf.get("per_run", 2)
    tok, uid, n = None, None, 0
    import threads
    tok = threads.token()

    # 같은 글을 한 회차에 두 번 보내지 않는다.
    # 2026-11-01 실측 사고: 「비데 본체」와 「비데 설치 부자재」가 둘 다 match 낱말로
    # 같은 글(#697 /bidet-valve-leak-check/)을 집어, per_run=2 가 **같은 주소 2건**으로
    # 나갔다. 사람이 보기엔 같은 글 재탕이고, 추천 피드에도 중복으로 들어간다.
    # 제품은 남아 있으니 다음 제품으로 넘어가면 그만이다 — /kok/ 로 떨어뜨리지 않는다.
    # (글이 있는 제품을 모아보기로 보내면 더 나쁜 링크가 된다.)
    sent_links = set()

    for prod in items:
        if n >= want:
            break
        hit = find_post(prod, site, posts)
        if not hit:
            print(f"[product] {prod['key']} — 픽담에 글이 없습니다. 건너뜁니다"
                  f"(모아보기로 보내지 않는다 · 2026-11-13 F 지시).")
            need_post.append({"key": prod["key"], "name": prod["name"]})
            continue
        link = hit["url"]
        if link in sent_links:
            print(f"[product] {prod['key']} 는 이번 회차에 이미 보낸 글과 같은 주소입니다 — 다음 제품으로.")
            continue
        meta = common.page_meta(link)
        if not meta["ok"]:
            print(f"[product] {link} 가 살아있지 않습니다 — 건너뜁니다.")
            continue
        # 설정에 적힌 계정이 맞는지 확인하고 간다. 예전에는 expect 를 넘기지 않아,
        # 토큰을 잘못 받으면 **개인 계정에 제휴 글이 올라갔다** — 되돌릴 수 없는 사고다
        # (12/04 코드리뷰 P0 #5). threads.py 의 일반 게시 경로는 이미 이렇게 한다.
        uid = uid or threads.user_id(tok, (c.get("threads") or {}).get("expect_username"))
        text = compose(prod, link, site, meta.get("desc", ""))
        pid = threads.publish_one(text, tok, uid)
        if not pid:
            continue
        rec = {
            "key": prod["key"], "name": prod["name"], "thread_id": pid,
            "link": link, "matched_post": (hit or {}).get("id"),
            "at": common.now_kst().isoformat(timespec="seconds"),
        }
        # 파트너스 증빙 스크린샷을 사람이 찍어야 한다 — 글 주소가 장부에 있어야 찾는다.
        perma = threads.permalink(pid, tok)
        if perma:
            rec["permalink"] = perma
        state["posts"].append(rec)
        sent_links.add(link)
        # 게시 직후 바로 저장한다. 루프 끝에서 한 번만 저장하면 2건째에서 죽을 때
        # 1건째 기록이 날아가고 **다음 날 같은 제품을 또 올린다**(12/04 P0 #6).
        common.save_json(STATE, state)
        print(f"[product] {prod['key']} → {perma or pid}  (글 #{hit['id']})")
        n += 1

    # 글이 없어 건너뛴 제품을 남긴다. 이게 픽토에게 줄 「다음에 쓸 글」 목록이고,
    # 동시에 "오늘 왜 2편이 안 나갔는지"의 답이다(상한 미달을 조용히 넘기지 않는다).
    if need_post:
        state["need_post"] = {"at": common.now_kst().isoformat(timespec="seconds"),
                              "items": need_post}
        print(f"[product] 글이 없어 건너뛴 제품 {len(need_post)}건: "
              f"{', '.join(x['key'] for x in need_post)} — 픽토에 글 요청 대상")
    common.save_json(STATE, state)
    print(f"[product] {n}건 게시")
    return n


if __name__ == "__main__":
    import sys
    run(int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else None)
