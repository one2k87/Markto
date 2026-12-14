# -*- coding: utf-8 -*-
"""③ 문구 생성 → ④ 핀 이미지 → ⑤ 게시(텔레그램) → ⑥ 기록.

사용:  python make_pin.py            (설정의 per_run 만큼)
       python make_pin.py 1          (건수 지정)
       python make_pin.py 1 --dry    (LLM·전송 없이 이미지만 — 디자인 확인용)

핀터레스트 스팸 판정을 피하려고 **상한을 코드가 강제한다**: 하루 per_day건,
같은 글 재게시는 min_hours_between_same_post 이후에만. 사람이 실수로 여러 번
돌려도 초과분은 만들지 않는다.
"""
import glob
import os
import re
import shutil
import sys

import common
import pin_image

OUT = os.path.join(common.ROOT, "out")
GALLERY_KEEP = 30


def gallery_dir():
    """대시보드 갤러리 경로. **호출 시점에** common.ROOT를 읽는다.

    모듈 상수로 굳히면 테스트가 common.ROOT를 임시 폴더로 갈아끼워도 상수는 실제 레포를
    가리켜, 테스트가 진짜 dashboard/pins/에 파일을 쓴다(2026-09-09 실측: 커밋 직전에
    테스트 잔재 3장이 스테이징돼 있었다).
    """
    return os.path.join(common.ROOT, "dashboard", "pins")


def _to_telegram(path, copy, post, site, cfg, why):
    """핀터레스트가 안 될 때의 폴백 — 텔레그램으로 보낸다(11/22 이전의 정상 동작).

    여기서는 어떤 예외도 밖으로 내보내지 않는다. 한 사이트의 사고가 그날 유통 전체를
    멈추면 안 된다(11/23 run #79 에서 실제로 하루가 멈췄다).
    """
    print(f"[pinterest] {post['site']} 자동 게시 불가 — {why}")
    try:
        common.telegram_msg(
            f"[마크토] 핀터레스트 자동 게시가 안 돼 텔레그램으로 보냅니다"
            f" ({site['name']})\n{why}")
        return common.telegram_photo(path, caption(post, copy, site, cfg))
    except Exception as e:      # noqa: BLE001 — 폴백까지 실패해도 그날을 멈추지 않는다
        print(f"[fallback] 텔레그램 전송도 실패 — {e}")
        return False


def publish_to_gallery(path, keep=GALLERY_KEEP):
    """핀 이미지를 대시보드가 볼 수 있는 곳으로 복사하고, 최근 keep장만 남긴다.

    out/은 커밋하지 않는다(.gitignore) — 레포가 이미지로 불어나면 곤란하다.
    다만 대시보드에서 이미지를 보고 폰으로 저장하는 것이 수동 게시의 핵심 동작이라,
    최근 것만 레포에 둔다(3건/일 × 30장 ≈ 1.5MB로 묶인다).
    """
    gal = gallery_dir()
    os.makedirs(gal, exist_ok=True)
    dst = os.path.join(gal, os.path.basename(path))
    shutil.copyfile(path, dst)
    imgs = sorted(glob.glob(os.path.join(gal, "*.png")), key=os.path.getmtime)
    for old in imgs[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass          # 지우지 못해도 파이프라인을 세우지 않는다(다음 실행이 다시 시도한다)
    return dst

PROMPT = """너는 한국 핀터레스트에서 블로그 유입을 만드는 카피라이터다.
아래 글 하나를 핀으로 만들 문구를 쓴다.

[글 제목] {title}
[글 요약] {excerpt}
[사이트] {site_name} — {tagline}

규칙
- image_text: **핀 이미지 안에 크게 들어갈 문구.** 22자 이내. 검색어가 아니라 '멈추게 하는 말'.
  글 제목을 그대로 베끼지 말고, 독자가 궁금해할 지점 하나로 좁힌다. 물음표는 최대 1개.
- title: 핀 제목. 40자 이내. 사람들이 검색할 법한 말이 앞쪽에 오게 쓴다.
- description: 200자 이내. 첫 문장에 핵심 검색 키워드를 자연스럽게 넣고,
  글을 열면 무엇을 알 수 있는지 구체적으로 쓴다. 과장·낚시 금지.
- kicker: 이미지 안 작은 칩에 넣을 분류. 2~6자(예: 주방, 살까 말까, 생활 점검).
- hashtags: 한국어 해시태그 {tag_n}개. # 없이 단어만. 너무 일반적인 것(#일상) 금지.

금지
- 이모지를 절대 쓰지 않는다(이미지·문구 모두). 렌더링이 깨진다.
- 가격·할인율 등 시간이 지나면 틀려질 수치를 단정하지 않는다.

JSON 스키마: {{"image_text":"","title":"","description":"","kicker":"","hashtags":[]}}"""


def clip(s, n):
    """n자 이내로 자르되 **낱말 중간에서 끊지 않는다.**
    2026-09-09 첫 실행 실측: 폴백 제목이 그대로 잘려 "…1,000만원 "으로 끝났다."""
    s = (s or "").strip()
    if len(s) <= n:
        return s
    cut = s[:n]
    sp = max(cut.rfind(" "), cut.rfind("·"), cut.rfind(","))
    if sp >= n * 0.6:            # 너무 앞에서 끊기면 그냥 n자로 둔다
        cut = cut[:sp]
    return cut.rstrip(" ,·-—") 


def fallback_copy(post, site, tag_n=4):
    """LLM 없이도 파이프라인이 굴러가게 하는 최소 문구.
    (키 미등록·쿼터 초과 상황에서 '아무것도 안 만들어짐'보다 낫다. 품질은 LLM 경로가 담당한다.)"""
    t = re.sub(r"\s*[\|\-–—]\s*.*$", "", post["title"]).strip()
    return {
        "image_text": clip(t, 22),
        "title": clip(post.get("seo_title") or post["title"], 40),
        "description": (post.get("seo_desc") or post.get("excerpt") or post["title"])[:200],
        "kicker": site.get("tagline", "")[:6],
        "hashtags": [],
        "_fallback": True,
    }


def _drop_site_suffix(title, site):
    """제목 끝의 「 - <사이트명>…」 꼬리를 뗀다.

    사이트명으로만 자른다 — 일반 구분자 기준으로 자르면 「… 해결 3가지 - 꼭 확인」 처럼
    내용의 일부를 날린다.
    """
    name = (site.get("name") or "").strip()
    if not name:
        return title
    return re.sub(rf"\s*[-|–—]\s*{re.escape(name)}.*$", "", title or "").strip()


def make_copy(post, site, cfg, dry=False):
    if dry or not (os.getenv("LLM_API_KEY") or os.getenv("LLM_API_KEY_PAID")):
        return fallback_copy(post, site, cfg["pin"]["hashtags_max"])
    # 원천 우선순위: Rank Math 설명 > 요약(excerpt). 요약은 본문 첫 문단이라
    # 잘린 조각·고지문이 섞여 들어왔다(9/14 "평대 정수기" 실측). 픽토가 전 글에
    # rank_math_description을 채워 뒀으므로 그쪽이 답과 숫자를 앞에 둔 더 좋은 재료다.
    source = (post.get("seo_desc") or post.get("excerpt") or "")[:600]
    p = PROMPT.format(title=post.get("seo_title") or post["title"], excerpt=source,
                      site_name=site["name"], tagline=site.get("tagline", ""),
                      tag_n=cfg["pin"]["hashtags_max"])
    try:
        j = common.llm_json(p, max_tokens=1200, temperature=0.8)
    except Exception as e:                       # noqa: BLE001 — 어떤 실패든 폴백으로 계속 간다
        print(f"[copy] LLM 실패({e}) — 폴백 문구 사용")
        return fallback_copy(post, site, cfg["pin"]["hashtags_max"])
    j["image_text"] = strip_emoji(j.get("image_text") or post["title"])[:26]
    j["title"] = strip_emoji(j.get("title") or post["title"])[:cfg["pin"]["title_max"]]
    j["description"] = strip_emoji(j.get("description") or "")[:cfg["pin"]["desc_max"]]
    j["kicker"] = strip_emoji(j.get("kicker") or "")[:8]
    tags = [strip_emoji(str(t)).lstrip("#").strip() for t in (j.get("hashtags") or [])]
    j["hashtags"] = [t for t in tags if t][:cfg["pin"]["hashtags_max"]]
    # 제목·설명은 사람이 검색 노출용으로 다듬어 둔 Rank Math 값을 그대로 쓴다.
    # 이미지 문구·키커·해시태그만 LLM 몫이다 — 그건 Rank Math에 없는 값이다.
    if post.get("seo_title"):
        # 예전에는 여기서 글자 수로 **그냥 잘랐다.** SEO 제목은 끝에 「 - 원더랜드 생활정보」
        # 같은 사이트명이 붙어 있어서, 핀 제목이 「… 5분 만에 끝내기 - 원더」 처럼 반토막
        # 난 채로 공개됐다(2026-12-14 핀터레스트 프로필 실측). 사이트명을 떼고 clip 으로
        # 낱말 경계에서 자른다.
        j["title"] = clip(_drop_site_suffix(strip_emoji(post["seo_title"]), site),
                          cfg["pin"]["title_max"])
    if post.get("seo_desc"):
        j["description"] = strip_emoji(post["seo_desc"])[:cfg["pin"]["desc_max"]]
    return j


_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE00-\U0000FE0F\U00002190-\U000021FF⬀-⯿]")


def strip_emoji(s):
    """LLM이 규칙을 어기고 이모지를 넣어도 이미지에 두부(⃞)가 찍히지 않도록 마지막 방어선."""
    return re.sub(r"\s+", " ", _EMOJI.sub("", s or "")).strip()


def caption(post, copy, site, cfg):
    """텔레그램으로 보낼 수동 게시용 안내문. 폰에서 그대로 복사해 핀에 붙여넣는다."""
    tags = " ".join("#" + t for t in copy.get("hashtags", []))
    link = common.with_utm(post["url"], site)
    # 머리에 앱 표기를 붙인다 — 네 앱이 텔레그램 한 채널을 공유하므로(공유_경계.md 1절)
    return (f"📌 마크토 · [핀 준비] {site['name']} · 보드: {site.get('board', '')}\n\n"
            f"■ 제목\n{copy['title']}\n\n"
            f"■ 설명\n{copy['description']}\n{tags}\n\n"
            f"■ 링크\n{link}\n\n"
            f"(원문: {post['title']})")


def run(n=None, dry=False):
    cfg = common.cfg()
    q = common.load_json("queue.json", {"items": []})
    items = q.get("items", [])
    if not items:
        print("[make] 큐가 비었습니다 — 먼저 collect.py를 실행하세요")
        return []

    pins = common.load_json("pins.json", {"pins": []})
    today = common.today_kst()
    made_today = sum(1 for p in pins["pins"] if str(p.get("made_at", ""))[:10] == today)
    room = max(0, cfg["quota"]["per_day"] - made_today)
    want = n if n is not None else cfg["quota"]["per_run"]
    want = min(want, room)
    if want <= 0:
        print(f"[make] 오늘 상한({cfg['quota']['per_day']}건) 도달 — 생성하지 않습니다")
        return []

    # 보낸 적이 있는 글만 「끝난 것」으로 친다. 예전에는 sent=False 인 실패 기록까지
    # 차단해, 한 번 실패한 글은 **영구히 다시 시도되지 않았다**(12/04 코드리뷰 P0 #1).
    # ※ 같은 항목의 「min_hours 경과분 해제(30일 재게시)」는 F 지시로 첫 판매 전까지 보류다.
    done_ids = {(p.get("site"), p.get("post_id")) for p in pins["pins"] if p.get("sent")}
    made = []

    # ── 사이트별 최소 몫 (2026-11-10 F 승인) ────────────────────────────────
    # 11/3~11/9 핀 14건이 **전부 원더랜드**였다(픽담 마지막 핀 11/2 #724). 원더랜드가
    # 하루 2편 발행하며 큐 앞단을 차지해 픽담이 밀렸고, 픽담은 쿠팡 수수료 경로라
    # 핀이 멈추면 B경로 유입도 같이 멈춘다. 큐 순서가 아니라 **몫**으로 가른다.
    #
    # 2단 통과로 구현한다. 「큐 앞쪽 N개를 그 사이트 글로 정렬」하는 방식은 그 N개가
    # 중간에 걸러지면(이미 핀이 있음·글이 내려감·채널 꺼짐) 몫이 조용히 다른 사이트로
    # 넘어간다. 1단은 그 사이트만 보며 큐를 끝까지 내려가므로 걸러짐에 영향받지 않고,
    # 쓸 글이 정말 없으면 2단이 남은 몫을 채운다 — **핀을 굶기지는 않는다.**
    picked = set()
    passes = [(k, int(v)) for k, v in (cfg["quota"].get("min_per_site") or {}).items()
              if int(v) > 0]
    passes.append((None, want))        # 2단: 남은 몫을 큐 순서대로

    for only_site, target in passes:
        got = 0
        for post in items:
            if len(made) >= want or got >= target:
                break
            if only_site and post["site"] != only_site:
                continue
            key = (post["site"], post["id"])
            if key in done_ids or key in picked:
                continue
            # 채널별 차단이 먼저다. 원더랜드는 핀터레스트 소유권이 확인될 때까지
            # 큐에 들어와도 핀을 만들지 않는다(9/8 사용자 결정). 네트워크 왕복 전에 끊는다.
            site = common.site_by_key(post["site"], cfg)
            if not common.site_on(site, "pinterest"):
                continue

            # 수집 이후 글이 내려갔을 수 있다 — 죽은 링크를 가리키는 핀은 만들지 않는다.
            # 같은 왕복에서 Rank Math 제목·설명도 받아 핀 문구의 원천으로 쓴다.
            if not dry:
                meta = common.page_meta(post["url"])
                if not meta["ok"]:
                    continue
                post["seo_title"], post["seo_desc"] = meta["title"], meta["desc"]
            copy = make_copy(post, site, cfg, dry=dry)
            path = os.path.join(OUT, f"pin_{post['site']}_{post['id']}.png")
            pin_image.render_pin(path, site, copy["image_text"],
                                 subtitle=copy["title"] if copy["title"] != copy["image_text"] else "",
                                 kicker=copy.get("kicker", ""), cfg_pin=cfg["pin"])
            print(f"[make] {post['site']}#{post['id']} → {os.path.basename(path)} · {copy['title']}")
            if not dry:
                publish_to_gallery(path)      # 대시보드에서 보고 폰으로 저장하기 위한 사본

            sent = False
            mode_used = cfg["publish"]["mode"]
            if not dry and cfg["publish"]["mode"] == "telegram":
                sent = common.telegram_photo(path, caption(post, copy, site, cfg))
            elif not dry and cfg["publish"]["mode"] == "pinterest":
                import publish
                try:
                    sent = publish.publish_pin(path, copy, post, site, cfg)
                except BaseException as e:       # noqa: BLE001 — 아래 주석 참고
                    # 2026-11-23 run #79 실측(첫 자동 게시 시도): 시크릿이 없으면
                    # publish.access_token() 이 **SystemExit** 을 던진다. RuntimeError 만
                    # 잡던 방어선을 그대로 뚫고 나가 프로세스가 종료됐고, 뒤 단계
                    # (색인 통보·스레드 게시·상품 포스트·기록 커밋)가 전부 건너뛰어졌다.
                    # 핀터레스트 한 곳의 문제로 유통 전체가 하루 멈춘 것이다.
                    # 그래서 여기서는 **어떤 실패든** 붙잡아 텔레그램 폴백(=11/22 이전의
                    # 정상 동작)으로 내려가고, 절대 밖으로 올려보내지 않는다.
                    # SystemExit·KeyboardInterrupt 까지 잡으려고 BaseException 을 쓴다.
                    if isinstance(e, KeyboardInterrupt):
                        raise
                    mode_used = "telegram_fallback"
                    sent = _to_telegram(path, copy, post, site, cfg, e)

                # publish_pin 은 4xx·5xx 에서 **예외 대신 False** 를 돌려준다. 위 except 는
                # 그걸 못 잡으므로 여기서 한 번 더 받는다. 예전에는 이 경우 폴백도 못 타고
                # 장부에만 기록돼 큐에서 빠졌다 — **그 글은 영영 게시되지 않았다**
                # (12/04 코드리뷰 P0 #2).
                if not sent:
                    mode_used = "telegram_fallback"
                    sent = _to_telegram(path, copy, post, site, cfg,
                                        "핀터레스트가 게시를 거부했습니다")

            # 핀터레스트도 텔레그램도 실패했으면 **장부에 남기지 않는다.** 남기면 큐에서
            # 빠지고 done_ids 에 들어가 그 글이 유실된다. 아무 데도 못 보냈으면
            # 큐에 그대로 두고 다음 실행이 다시 집게 한다(12/04 P0 #2).
            # ※ telegram 모드는 해당 없다 — 거기서 sent=False 는 「텔레그램 자격이 없다」는
            #   뜻일 뿐이고(핀 이미지는 만들어졌다), 핀터레스트 전환 전의 정상 동작이었다.
            if not dry and not sent and cfg["publish"]["mode"] == "pinterest":
                print(f"[make] {post['site']}#{post['id']} — 어디에도 못 보내 큐에 남겨 둡니다")
                continue

            rec = {
                "site": post["site"], "post_id": post["id"], "post_title": post["title"],
                "url": common.with_utm(post["url"], site),
                "pin_title": copy["title"], "pin_desc": copy["description"],
                "hashtags": copy.get("hashtags", []), "image": os.path.relpath(path, common.ROOT),
                "made_at": common.now_kst().isoformat(timespec="seconds"),
                "sent": bool(sent), "mode": mode_used,
                # publish_pin 은 성공하면 **핀 id 문자열**을 돌려준다. 예전엔 그걸 bool 로만
                # 쓰고 버렸는데, 그러면 나중에 「이 핀이 얼마나 노출됐나」를 되짚을 손잡이가
                # 없다 — 30일 재게시 효과를 2주 뒤 비교하려면 id 가 필요하다(11/24 run #80).
                "pin_id": sent if isinstance(sent, str) and sent else None,
                "posted_at": (common.now_kst().isoformat(timespec="seconds")
                              if isinstance(sent, str) and sent else None),
            }
            if copy.get("_fallback"):
                rec["fallback_copy"] = True
            if not dry:
                pins["pins"].append(rec)
                # 게시 직후 바로 저장한다. 루프 끝에서 한 번만 저장하면 2건째에서 죽을 때
                # 1건째 기록이 날아가고 **다음 날 같은 글을 또 올린다**(12/04 P0 #6).
                common.save_json("pins.json", pins)
                q["items"] = [it for it in q["items"]
                              if (it["site"], it["id"]) != (post["site"], post["id"])]
                common.save_json("queue.json", q)
            made.append(rec)
            picked.add(key)
            got += 1
        if len(made) >= want:
            break

    if not dry:
        # 건마다 이미 저장했다(P0 #6). 여기서는 마무리로 한 번 더 맞춰 둔다.
        common.save_json("pins.json", pins)
        used = {(m["site"], m["post_id"]) for m in made}
        q["items"] = [it for it in q["items"] if (it["site"], it["id"]) not in used]
        common.save_json("queue.json", q)
    print(f"[make] {len(made)}건 생성 (오늘 누적 {made_today + len(made)}/{cfg['quota']['per_day']})")
    return made


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    run(int(args[0]) if args else None, dry="--dry" in sys.argv)
