# -*- coding: utf-8 -*-
"""마크토 테스트 — 네트워크·LLM 없이 도는 것만 담는다.

실행: python -m unittest discover -s tests -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import common          # noqa: E402
import collect         # noqa: E402
import make_pin        # noqa: E402
import pin_image       # noqa: E402
import indexnow        # noqa: E402


class _Resp:
    """requests 응답 대역 — 네트워크 없이 상태코드·본문만 흉내낸다."""

    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Base(unittest.TestCase):
    """data/를 임시 폴더로 갈아끼워 실제 상태 파일을 건드리지 않는다."""

    def setUp(self):
        self.real_root = common.ROOT
        self.real_wp = common.wp_posts
        self.tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.tmp, "data"))
        shutil.copy(os.path.join(self.real_root, "markto.json"), self.tmp)
        # 🔴 2026-11-23: publish.mode 를 pinterest 로 켜자 **테스트가 실제 핀터레스트 API를
        # 때리기 시작했다**(TestQuota·TestGallery·TestSiteShare 10건 ERROR). 러너에는 토큰이
        # 있으므로 그대로 뒀으면 **테스트가 진짜 핀을 만들 수도** 있었다.
        # 테스트용 사본은 항상 telegram 으로 내린다 — 게시 경로를 보는 테스트는 그 안에서
        # 직접 mode 를 바꿔 쓴다(TestAccessTier.test_보드를_못_찾아도_…).
        _cfg_path = os.path.join(self.tmp, "markto.json")
        with open(_cfg_path, encoding="utf-8") as _f:
            _c = json.load(_f)
        _c["publish"]["mode"] = "telegram"
        with open(_cfg_path, "w", encoding="utf-8") as _f:
            json.dump(_c, _f, ensure_ascii=False, indent=2)
        common.ROOT = self.tmp
        make_pin.OUT = os.path.join(self.tmp, "out")
        # 테스트가 실제 LLM·텔레그램을 부르지 않도록 시크릿을 잠시 걷어낸다
        # (러너에는 시크릿이 있으므로 이 격리가 없으면 CI에서 진짜 API를 때린다)
        self.env = {k: os.environ.pop(k, None)
                    for k in ("LLM_API_KEY", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID",
                              # 핀터레스트 자격증명도 걷어낸다 — 위 주석 참고.
                              "PINTEREST_APP_ID", "PINTEREST_APP_SECRET",
                              "PINTEREST_REFRESH_TOKEN", "PINTEREST_BOARD_ID_PICKDAM",
                              "PINTEREST_BOARD_ID_WONTHELAND")}
        # 생사 확인은 기본으로 "살아있음"을 돌려준다. 실제로 네트워크를 때리면
        # 테스트가 느려지고(막힌 환경에서 타임아웃마다 15초) 외부 상태에 의존하게 된다.
        # 가드 자체는 TestLiveGuard가 requests를 직접 대역으로 바꿔 검증한다.
        self.real_is_live = common.is_live
        common.is_live = lambda url, timeout=15: True
        self.real_page_meta = common.page_meta
        common.page_meta = lambda url, timeout=20: {"ok": True, "status": 200,
                                                    "title": "", "desc": ""}

    def tearDown(self):
        common.ROOT = self.real_root
        common.wp_posts = self.real_wp
        common.is_live = self.real_is_live
        common.page_meta = self.real_page_meta
        make_pin.OUT = os.path.join(self.real_root, "out")
        for k, v in self.env.items():
            if v is not None:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def post(self, pid=1, title="자취방 전기밥솥 고르는 기준", site="pickdam"):
        return {"id": pid, "site": site, "title": title,
                "url": f"https://pickdam.com/?p={pid}", "excerpt": "요약입니다",
                "date": "2026-09-01T07:00:00", "categories": []}


class TestConfig(Base):
    def test_두_사이트가_모든_채널에_들어가_있다(self):
        # 2026-10-14: 핀터레스트 소유권 표시 완료를 실측 확인해 원더랜드를 양쪽 다 켰다.
        # 채널 분리 장치 자체는 TestChannels 가 지킨다 — 설정이 바뀌어도 그쪽은 안 흔들린다.
        for ch in (None, "pinterest", "threads"):
            self.assertEqual([s["key"] for s in common.sites(channel=ch)],
                             ["pickdam", "wontheland"], f"channel={ch}")

    def test_핀_비율은_2대3_고정(self):
        p = common.cfg()["pin"]
        self.assertAlmostEqual(p["width"] / p["height"], 2 / 3, places=6)


class TestUtm(Base):
    def test_utm이_붙는다(self):
        s = common.site_by_key("pickdam")
        self.assertIn("utm_source=pinterest", common.with_utm("https://pickdam.com/a/", s))

    def test_이미_utm이_있으면_덧붙이지_않는다(self):
        s = common.site_by_key("pickdam")
        u = "https://pickdam.com/a/?utm_source=x"
        self.assertEqual(common.with_utm(u, s), u)

    def test_쿼리가_있으면_앰퍼샌드로_잇는다(self):
        s = common.site_by_key("pickdam")
        self.assertIn("?p=3&utm_source=", common.with_utm("https://pickdam.com/?p=3", s))


class TestHtml(Base):
    def test_태그와_엔티티를_지운다(self):
        self.assertEqual(common.strip_html("<p>가&amp;나  <b>다</b></p>"), "가&나 다")


class TestCollect(Base):
    def test_이미_핀을_만든_글은_큐에서_빠진다(self):
        posts = [self.post(1), self.post(2)]
        common.save_json("pins.json", {"pins": [{
            "site": "pickdam", "post_id": 1,
            "made_at": common.now_kst().isoformat(timespec="seconds")}]})
        # 사이트가 둘이 되었으므로 스텁도 사이트를 가려야 한다(2026-10-14).
        common.wp_posts = lambda site, **kw: list(posts) if site["key"] == "pickdam" else []
        q = collect.build_queue()
        self.assertEqual([i["id"] for i in q], [2])

    def test_30일이_지나면_재게시_후보로_풀린다(self):
        old = (common.now_kst() - timedelta(days=40)).isoformat(timespec="seconds")
        common.save_json("pins.json", {"pins": [{"site": "pickdam", "post_id": 1, "made_at": old}]})
        common.wp_posts = lambda site, **kw: ([self.post(1)] if site["key"] == "pickdam" else [])
        q = collect.build_queue()
        self.assertEqual([i["id"] for i in q], [1])

    def test_오래된_글이_먼저_나온다(self):
        a, b = self.post(1), self.post(2)
        a["date"], b["date"] = "2026-09-05T00:00:00", "2026-08-01T00:00:00"
        common.wp_posts = lambda site, **kw: ([a, b] if site["key"] == "pickdam" else [])
        q = collect.build_queue()
        self.assertEqual([i["id"] for i in q], [2, 1])


class TestQuota(Base):
    def setUp(self):
        super().setUp()
        common.save_json("queue.json", {"items": [self.post(i) for i in range(1, 9)]})

    def test_실행당_건수를_지킨다(self):
        made = make_pin.run(2, dry=False)
        self.assertEqual(len(made), 2)

    def test_하루_상한을_넘기지_않는다(self):
        cap = common.cfg()["quota"]["per_day"]
        make_pin.run(cap, dry=False)
        self.assertEqual(make_pin.run(3, dry=False), [])

    def test_소진된_글은_큐에서_제거된다(self):
        made = make_pin.run(1, dry=False)
        left = {i["id"] for i in common.load_json("queue.json", {"items": []})["items"]}
        self.assertNotIn(made[0]["post_id"], left)

    def test_같은_글을_두_번_만들지_않는다(self):
        a = make_pin.run(1, dry=False)
        b = make_pin.run(1, dry=False)
        self.assertNotEqual(a[0]["post_id"], b[0]["post_id"])


class TestGallery(Base):
    """대시보드 갤러리 — 최근 N장만 남기고, 테스트가 실제 레포를 오염시키지 않는지."""

    def test_핀_이미지가_갤러리로_복사된다(self):
        common.save_json("queue.json", {"items": [self.post(1)]})
        make_pin.run(1, dry=False)
        gal = os.path.join(self.tmp, "dashboard", "pins")
        self.assertEqual(len(os.listdir(gal)), 1)

    def test_갤러리는_실제_레포를_건드리지_않는다(self):
        # gallery_dir()이 호출 시점에 common.ROOT를 읽어야 한다(상수로 굳히면 실제 레포에 쓴다)
        self.assertTrue(make_pin.gallery_dir().startswith(self.tmp))

    def test_오래된_이미지는_상한만큼만_남는다(self):
        import time
        gal = os.path.join(self.tmp, "dashboard", "pins")
        os.makedirs(gal, exist_ok=True)
        src = os.path.join(self.tmp, "seed.png")
        with open(src, "wb") as f:
            f.write(b"x")
        for i in range(5):
            with open(os.path.join(gal, f"old{i}.png"), "wb") as f:
                f.write(b"x")
            os.utime(os.path.join(gal, f"old{i}.png"), (1000 + i, 1000 + i))
        make_pin.publish_to_gallery(src, keep=3)
        self.assertEqual(len(os.listdir(gal)), 3)


class TestCopy(Base):
    def test_이모지는_문구에서_제거된다(self):
        self.assertEqual(make_pin.strip_emoji("좋아요 👍 정말 ✅"), "좋아요 정말")

    def test_키가_없으면_폴백_문구로_계속_간다(self):
        c = make_pin.make_copy(self.post(), common.site_by_key("pickdam"), common.cfg())
        self.assertTrue(c["_fallback"])
        self.assertTrue(c["title"])

    def test_폴백_제목은_낱말_중간에서_끊지_않는다(self):
        long = "새 아파트 시스템 가전, 2026년 9월 4인 가족 기준 1,000만원 절약하는 설치 전략"
        c = make_pin.fallback_copy({"title": long, "excerpt": ""}, common.site_by_key("pickdam"))
        self.assertLessEqual(len(c["title"]), 40)
        self.assertFalse(c["title"].endswith(" "))
        self.assertTrue(long.startswith(c["title"]))

    def test_짧은_제목은_그대로_둔다(self):
        c = make_pin.fallback_copy({"title": "건조기 필터", "excerpt": ""},
                                   common.site_by_key("pickdam"))
        self.assertEqual(c["title"], "건조기 필터")

    def test_캡션에_링크와_보드가_들어간다(self):
        site = common.site_by_key("pickdam")
        cfg = common.cfg()
        cap = make_pin.caption(self.post(), make_pin.make_copy(self.post(), site, cfg, dry=True),
                               site, cfg)
        self.assertIn("utm_source=pinterest", cap)
        self.assertIn(site["board"], cap)


class TestAccessTier(Base):
    """trial 등급으로 자동 게시가 켜지는 사고를 막는 가드."""

    def test_trial이면_게시를_거부한다(self):
        import publish
        cfg = common.cfg()
        cfg["publish"]["access_tier"] = "trial"
        with self.assertRaises(SystemExit):
            publish.require_standard_access(cfg)

    def test_standard이면_통과한다(self):
        import publish
        cfg = common.cfg()
        cfg["publish"]["access_tier"] = "standard"
        publish.require_standard_access(cfg)      # 예외 없이 통과해야 한다

    def test_등급이_비어_있으면_trial로_간주한다(self):
        import publish
        cfg = common.cfg()
        cfg["publish"].pop("access_tier", None)
        with self.assertRaises(SystemExit):
            publish.require_standard_access(cfg)

    def test_설정이_standard로_전환돼_있다(self):
        """2026-11-23 핀터레스트가 Standard 액세스를 승인했다(콘솔 실측:
        앱 1610207 「Standard 액세스 활성화됨」). 이전 테스트는 「아직 trial이다」를
        고정하고 있었는데, 승인이 났으므로 **반대 방향으로 고정한다** —
        누가 trial 로 되돌리면 게시가 조용히 멈추므로 그걸 테스트가 잡는다."""
        self.assertEqual(common.cfg()["publish"]["access_tier"], "standard")

    def _게시_실패_폴백(self, exc):
        """핀터레스트 게시가 exc 로 실패할 때 make_pin.run 이 무엇을 하는지 돌려준다."""
        import publish
        cfg = common.cfg()
        cfg["publish"]["mode"] = "pinterest"
        orig_cfg, orig_pub = common.cfg, publish.publish_pin
        common.cfg = lambda *a, **k: cfg

        def boom(*a, **k):
            raise exc
        publish.publish_pin = boom
        msgs, photos = [], []
        orig_msg, orig_photo = common.telegram_msg, common.telegram_photo
        common.telegram_msg = lambda m: msgs.append(m)
        common.telegram_photo = lambda path, cap: (photos.append(path), True)[1]
        common.save_json("queue.json", {"items": [self.post(1), self.post(2)]})
        try:
            made = make_pin.run(2, dry=False)
        finally:
            common.cfg, publish.publish_pin = orig_cfg, orig_pub
            common.telegram_msg, common.telegram_photo = orig_msg, orig_photo
        return made, msgs, photos

    def test_큐가_한쪽에_쏠려도_두_사이트가_하루씩_나간다(self):
        """두 번 똑같이 당한 실패다. 11/3~11/9 에는 원더랜드가 큐를 다 차지해 픽담 핀이
        멈췄고(→ min_per_site pickdam:1), 11/24 에는 거울상으로 픽담 10건이 큐 앞단을
        채워 저녁 실행 2장이 모두 픽담이 되고 원더랜드가 3일째 0건이었다.
        per_run=2 는 **사이트당 1장씩**으로 고정돼야 한다."""
        cfg = common.cfg()
        cfg["publish"]["mode"] = "telegram"
        orig_cfg = common.cfg
        common.cfg = lambda *a, **k: cfg
        # 큐 앞단을 픽담이 통째로 차지한 11/24 상황 그대로
        items = [self.post(i, site="pickdam") for i in range(1, 9)]
        items += [self.post(100 + i, site="wontheland") for i in range(1, 4)]
        common.save_json("queue.json", {"items": items})
        try:
            made = make_pin.run(2, dry=False)
        finally:
            common.cfg = orig_cfg
        sites = sorted(r["site"] for r in made)
        self.assertEqual(sites, ["pickdam", "wontheland"],
                         f"사이트당 1장씩이어야 한다 — 실제 {sites}")

    def _게시_거부(self, tg_ok):
        """publish_pin 이 **예외 없이 False** 를 돌려주는 경우(4xx·5xx)."""
        import publish
        cfg = common.cfg()
        cfg["publish"]["mode"] = "pinterest"
        orig_cfg, orig_pub = common.cfg, publish.publish_pin
        orig_msg, orig_photo = common.telegram_msg, common.telegram_photo
        common.cfg = lambda *a, **k: cfg
        publish.publish_pin = lambda *a, **k: False
        common.telegram_msg = lambda m: None
        common.telegram_photo = lambda path, cap: tg_ok
        common.save_json("queue.json", {"items": [self.post(1)]})
        try:
            made = make_pin.run(1, dry=False)
        finally:
            common.cfg, publish.publish_pin = orig_cfg, orig_pub
            common.telegram_msg, common.telegram_photo = orig_msg, orig_photo
        return made

    def test_핀터레스트가_거부하면_텔레그램으로_내려간다(self):
        """12/04 코드리뷰 P0 #2. publish_pin 은 4xx·5xx 에서 예외가 아니라 False 를
        돌려준다. 예전 방어선은 예외만 잡아서 이 경우 폴백을 못 타고, 그런데도 장부에
        기록돼 큐에서 빠졌다 — **그 글은 영영 게시되지 않았다.**"""
        made = self._게시_거부(tg_ok=True)
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0]["mode"], "telegram_fallback")

    def test_어디에도_못_보내면_큐에_남긴다(self):
        """같은 항목의 뒷면. 핀터레스트도 텔레그램도 실패했는데 장부에 남기면
        큐에서 빠지고 done_ids 에 들어가 글이 유실된다. 아무 데도 못 보냈으면 남긴다."""
        made = self._게시_거부(tg_ok=False)
        self.assertEqual(made, [], "못 보낸 글을 장부에 남기면 안 됩니다")
        left = [i["id"] for i in common.load_json("queue.json", {"items": []})["items"]]
        self.assertIn(1, left, "큐에 남아 다음 실행이 다시 집어야 합니다")

    def test_둘째_건에서_죽어도_첫째_기록은_남는다(self):
        """12/04 코드리뷰 P0 #6. 루프 끝에서 한 번만 저장하면 2건째에서 죽을 때
        1건째 기록이 날아가고 **다음 날 같은 글을 또 올린다.**"""
        import publish
        cfg = common.cfg()
        cfg["publish"]["mode"] = "pinterest"
        orig_cfg, orig_pub = common.cfg, publish.publish_pin
        common.cfg = lambda *a, **k: cfg
        calls = {"n": 0}

        def once_then_boom(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return "111"
            raise KeyboardInterrupt("두 번째에서 죽음")   # 폴백이 삼키지 않는 예외
        publish.publish_pin = once_then_boom
        common.save_json("queue.json", {"items": [self.post(1), self.post(2)]})
        try:
            with self.assertRaises(KeyboardInterrupt):
                make_pin.run(2, dry=False)
        finally:
            common.cfg, publish.publish_pin = orig_cfg, orig_pub
        saved = common.load_json("pins.json", {"pins": []})["pins"]
        self.assertEqual(len(saved), 1, "1건째는 디스크에 남아 있어야 합니다")
        self.assertEqual(saved[0]["pin_id"], "111")
        left = [i["id"] for i in common.load_json("queue.json", {"items": []})["items"]]
        self.assertNotIn(1, left, "1건째는 큐에서 빠져 있어야 합니다")
        self.assertIn(2, left, "2건째는 큐에 남아 다시 시도돼야 합니다")

    def test_게시_성공하면_핀id를_장부에_남긴다(self):
        """publish_pin 은 성공 시 핀 id 문자열을 돌려준다(11/24 run #80 실측:
        pin_id=1127096244309269138). 예전 코드는 bool 로만 쓰고 버려서 나중에
        노출을 되짚을 손잡이가 없었다 — 30일 재게시 효과 비교에 필요하다."""
        import publish
        cfg = common.cfg()
        cfg["publish"]["mode"] = "pinterest"
        orig_cfg, orig_pub = common.cfg, publish.publish_pin
        common.cfg = lambda *a, **k: cfg
        publish.publish_pin = lambda *a, **k: "1127096244309269138"
        common.save_json("queue.json", {"items": [self.post(1)]})
        try:
            made = make_pin.run(1, dry=False)
        finally:
            common.cfg, publish.publish_pin = orig_cfg, orig_pub
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0]["pin_id"], "1127096244309269138")
        self.assertEqual(made[0]["mode"], "pinterest")
        self.assertTrue(made[0]["posted_at"], "게시 시각도 남긴다")

    def test_보드를_못_찾으면_텔레그램으로_내려간다(self):
        """2026-11-23: 핀터레스트 계정에 「원더랜드 생활정보」 보드가 없었다(실측).
        find_board_id 가 RuntimeError 를 던지는데, 그대로 두면 그날 핀이 통째로 멈춘다.
        게시 실패는 **텔레그램 폴백**(11/22 이전의 정상 동작)으로 흡수한다."""
        made, msgs, photos = self._게시_실패_폴백(
            RuntimeError("보드 '원더랜드 생활정보' 를 찾지 못했습니다"))
        self.assertEqual(len(made), 2, "폴백으로라도 핀은 나가야 한다")
        self.assertTrue(all(r["mode"] == "telegram_fallback" for r in made),
                        "장부에 폴백이었음을 남긴다")
        self.assertEqual(len(photos), 2, "텔레그램으로 이미지를 보내야 한다")
        self.assertTrue(msgs and "보드" in msgs[0], "텔레그램으로 알려야 한다")

    def test_시크릿이_없어도_프로세스가_죽지_않는다(self):
        """2026-11-23 run #79 실측 — 첫 자동 게시 시도가 이렇게 깨졌다.
        publish.access_token() 은 시크릿이 없으면 **SystemExit** 을 던진다.
        RuntimeError 만 잡던 방어선을 뚫고 나가 프로세스가 종료됐고, 뒤 단계
        (색인 통보·스레드 게시·상품 포스트·기록 커밋)가 전부 건너뛰어졌다.
        → 핀터레스트 한 곳의 문제가 유통 전체를 멈추는 일은 다시 없어야 한다."""
        made, msgs, photos = self._게시_실패_폴백(
            SystemExit("PINTEREST_REFRESH_TOKEN 시크릿이 없습니다."))
        self.assertEqual(len(made), 2, "SystemExit 이 밖으로 새어 나가면 안 된다")
        self.assertTrue(all(r["mode"] == "telegram_fallback" for r in made))
        self.assertEqual(len(photos), 2)
        self.assertTrue(any("핀터레스트" in m for m in msgs), "텔레그램으로 알려야 한다")


class TestLLM가드(Base):
    """12/04 코드리뷰 P0 #7 — 통신 오류 미처리와 유료 키 폭증."""

    class _Resp:
        def __init__(self, code, payload=None):
            self.status_code, self._p, self.text = code, payload or {}, ""

        def json(self):
            return self._p

    OK = {"candidates": [{"content": {"parts": [{"text": "좋아요"}]},
                          "finishReason": "STOP"}]}

    def setUp(self):
        super().setUp()
        self.orig_post, self.orig_sleep = common.requests.post, common.time.sleep
        common.time.sleep = lambda *_a: None
        os.environ["LLM_API_KEY"] = "free"
        os.environ["LLM_MODEL"] = ""
        common._PAID_CALLS["n"] = 0

    def tearDown(self):
        common.requests.post, common.time.sleep = self.orig_post, self.orig_sleep
        for k in ("LLM_API_KEY", "LLM_API_KEY_PAID", "LLM_PAID_MAX_CALLS", "LLM_MODEL"):
            os.environ.pop(k, None)
        common._PAID_CALLS["n"] = 0
        super().tearDown()

    def test_통신_오류는_재시도로_넘긴다(self):
        """예전에는 requests 예외를 안 잡아 일시 타임아웃 한 번에 그날이 멈췄다."""
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise common.requests.RequestException("일시 타임아웃")
            return self._Resp(200, self.OK)
        common.requests.post = flaky
        self.assertEqual(common.llm("안녕"), "좋아요")
        self.assertEqual(calls["n"], 2, "한 번 실패 뒤 다시 시도해야 합니다")

    def test_유료_키는_상한을_넘기지_않는다(self):
        """무료 키 429 면 유료로 넘어가는데, 상한이 없으면 과금이 조용히 불어난다."""
        os.environ["LLM_API_KEY_PAID"] = "paid"
        os.environ["LLM_PAID_MAX_CALLS"] = "0"      # 유료 키를 아예 쓰지 않는다
        used = []

        def by_key(*a, **k):
            used.append(k["headers"]["x-goog-api-key"])
            return self._Resp(429)
        common.requests.post = by_key
        with self.assertRaises(RuntimeError):
            common.llm("안녕")
        self.assertNotIn("paid", used, "상한이 0이면 유료 키를 쓰면 안 됩니다")
        self.assertIn("free", used)


class TestPin제목(Base):
    """2026-12-14 핀터레스트 프로필 실측 — 공개된 핀 제목이 반토막 나 있었다."""

    def test_사이트명_꼬리를_떼고_낱말_경계에서_자른다(self):
        site = {"name": "원더랜드"}
        got = make_pin._drop_site_suffix(
            "아이폰 통화중 끊김 해결 3가지 말문 대본으로 5분 만에 끝내기 - 원더랜드 생활정보", site)
        self.assertEqual(got, "아이폰 통화중 끊김 해결 3가지 말문 대본으로 5분 만에 끝내기")
        self.assertNotIn("원더", make_pin.clip(got, 40),
                         "사이트명 조각이 제목에 남으면 안 됩니다")

    def test_내용_속_구분자는_건드리지_않는다(self):
        """사이트명이 아닌 하이픈까지 자르면 제목의 뜻이 날아간다."""
        site = {"name": "픽담"}
        t = "접이식 계량스푼 3-in-1 수납 비교"
        self.assertEqual(make_pin._drop_site_suffix(t, site), t)

class TestTelegramEnv(Base):
    """시크릿에 공백·따옴표가 섞여 들어오는 흔한 사고를 코드가 흡수하는지."""

    def test_공백과_따옴표를_떼낸다(self):
        os.environ["TELEGRAM_TOKEN"] = '  "123:abc"\n'
        os.environ["TELEGRAM_CHAT_ID"] = " '-1001234' "
        try:
            tok, chat = common._tg()
            self.assertEqual(tok, "123:abc")
            self.assertEqual(chat, "-1001234")
        finally:
            os.environ.pop("TELEGRAM_TOKEN", None)
            os.environ.pop("TELEGRAM_CHAT_ID", None)

    def test_값이_없으면_빈_문자열(self):
        self.assertEqual(common._tg(), ("", ""))


class TestImage(Base):
    def test_핀은_1000x1500으로_저장된다(self):
        from PIL import Image
        p = os.path.join(self.tmp, "out", "t.png")
        cfg = common.cfg()
        pin_image.render_pin(p, common.site_by_key("pickdam"), "무선 청소기 살까 말까",
                             subtitle="세 가지만 보면 됩니다", kicker="주방", cfg_pin=cfg["pin"])
        self.assertEqual(Image.open(p).size, (1000, 1500))

    def test_긴_제목도_카드_밖으로_넘치지_않는다(self):
        from PIL import Image
        p = os.path.join(self.tmp, "out", "long.png")
        cfg = common.cfg()
        long_title = "자취방 좁은 주방에서도 자리 안 차지하는 전기밥솥 고르는 기준 다섯 가지 정리"
        pin_image.render_pin(p, common.site_by_key("pickdam"), long_title, cfg_pin=cfg["pin"])
        im = Image.open(p).convert("RGB")
        # 카드(크림) 아래 여백 줄에 딥그린 배경만 남아야 한다 = 글자가 카드를 뚫지 않았다
        row = [im.getpixel((x, int(1500 * .77))) for x in range(60, 940, 20)]
        self.assertTrue(all(px == tuple(common.site_by_key("pickdam")["brand"]["bg"]) for px in row))

    def test_한국어_페이스를_인덱스로_박지_않고_이름으로_찾는다(self):
        p = pin_image.font_file("NotoSansCJK-Bold.ttc")
        from PIL import ImageFont
        fam = ImageFont.truetype(p, 12, index=pin_image.kr_index(p)).getname()[0]
        self.assertIn("KR", fam)


class TestPinterestToken(Base):
    """액세스 토큰 30일 만료 사고를 막는 층. 네트워크는 부르지 않는다."""

    def setUp(self):
        super().setUp()
        import publish
        self.publish = publish
        publish._cached.update(token=None, at=0)
        self.saved = {k: os.environ.pop(k, None) for k in
                      ("PINTEREST_TOKEN", "PINTEREST_REFRESH_TOKEN",
                       "PINTEREST_APP_ID", "PINTEREST_APP_SECRET")}

    def tearDown(self):
        self.publish._cached.update(token=None, at=0)
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        super().tearDown()

    def test_PINTEREST_TOKEN이_있으면_그대로_쓴다(self):
        """수동 1회 시험용 우회로 — 네트워크를 타지 않아야 한다."""
        os.environ["PINTEREST_TOKEN"] = "직접넣은토큰"
        self.assertEqual(self.publish.access_token(), "직접넣은토큰")

    def test_리프레시_토큰이_없으면_바로_멈춘다(self):
        os.environ["PINTEREST_APP_ID"] = "app"
        os.environ["PINTEREST_APP_SECRET"] = "sec"
        with self.assertRaises(SystemExit):
            self.publish.access_token()

    def test_앱_자격증명이_없으면_바로_멈춘다(self):
        os.environ["PINTEREST_REFRESH_TOKEN"] = "rt"
        with self.assertRaises(SystemExit):
            self.publish.access_token()

    def test_리프레시로_액세스_토큰을_받아_캐시한다(self):
        """같은 실행 안에서 여러 핀을 올려도 토큰 발급은 한 번뿐이어야 한다."""
        os.environ.update(PINTEREST_APP_ID="app", PINTEREST_APP_SECRET="sec",
                          PINTEREST_REFRESH_TOKEN="rt")
        calls = []

        def fake_post(url, headers=None, data=None, timeout=None):
            calls.append((url, data))
            return _Resp(200, {"access_token": "새토큰", "expires_in": 2592000})

        real = self.publish.requests.post
        self.publish.requests.post = fake_post
        try:
            self.assertEqual(self.publish.access_token(), "새토큰")
            self.assertEqual(self.publish.access_token(), "새토큰")
        finally:
            self.publish.requests.post = real
        self.assertEqual(len(calls), 1, "액세스 토큰을 매번 새로 받고 있다")
        self.assertTrue(calls[0][0].endswith("/oauth/token"))
        self.assertEqual(calls[0][1]["grant_type"], "refresh_token")

    def test_갱신_실패는_조용히_지나가지_않는다(self):
        """실패를 삼키면 그날부터 핀이 0건인데 워크플로는 초록으로 끝난다."""
        os.environ.update(PINTEREST_APP_ID="app", PINTEREST_APP_SECRET="sec",
                          PINTEREST_REFRESH_TOKEN="rt")
        sent = []
        real_post, real_tg = self.publish.requests.post, self.publish.common.telegram_msg
        self.publish.requests.post = lambda *a, **k: _Resp(401, {"message": "expired"})
        self.publish.common.telegram_msg = lambda m: sent.append(m)
        try:
            with self.assertRaises(SystemExit):
                self.publish.access_token()
        finally:
            self.publish.requests.post = real_post
            self.publish.common.telegram_msg = real_tg
        self.assertTrue(sent, "갱신 실패를 알리지 않았다")
        self.assertIn("oauth_setup.py", sent[0])

    def test_리프레시_토큰이_회전되면_사람에게_알린다(self):
        """새 리프레시 토큰은 시크릿에 자동 반영할 수 없다 — 알리지 않으면 언젠가 죽는다."""
        os.environ.update(PINTEREST_APP_ID="app", PINTEREST_APP_SECRET="sec",
                          PINTEREST_REFRESH_TOKEN="옛토큰")
        sent = []
        real_post, real_tg = self.publish.requests.post, self.publish.common.telegram_msg
        self.publish.requests.post = lambda *a, **k: _Resp(
            200, {"access_token": "a", "refresh_token": "새리프레시"})
        self.publish.common.telegram_msg = lambda m: sent.append(m)
        try:
            self.publish.access_token()
        finally:
            self.publish.requests.post = real_post
            self.publish.common.telegram_msg = real_tg
        self.assertTrue(sent, "리프레시 토큰 회전을 알리지 않았다")
        self.assertIn("PINTEREST_REFRESH_TOKEN", sent[0])

    def test_같은_리프레시_토큰이_돌아오면_알리지_않는다(self):
        os.environ.update(PINTEREST_APP_ID="app", PINTEREST_APP_SECRET="sec",
                          PINTEREST_REFRESH_TOKEN="rt")
        sent = []
        real_post, real_tg = self.publish.requests.post, self.publish.common.telegram_msg
        self.publish.requests.post = lambda *a, **k: _Resp(
            200, {"access_token": "a", "refresh_token": "rt"})
        self.publish.common.telegram_msg = lambda m: sent.append(m)
        try:
            self.publish.access_token()
        finally:
            self.publish.requests.post = real_post
            self.publish.common.telegram_msg = real_tg
        self.assertFalse(sent, "회전이 없었는데 알림을 보냈다")


class TestOauthSetup(Base):
    """제출 영상용 스크립트 — 잘못된 값으로 심사에 나가지 않도록 상수를 고정한다."""

    def test_리다이렉트는_공식_quickstart와_같은_값(self):
        import oauth_setup
        self.assertEqual(oauth_setup.REDIRECT_URI, "http://localhost:8085/")

    def test_최소_스코프만_요청한다(self):
        """boards:write 가 빠지면 POST /v5/pins 가 401 로 거절당한다(2026-10-13 실측).
        데모 녹화 1회를 통째로 날린 원인이라 상수로 고정해 둔다."""
        import oauth_setup
        got = set(oauth_setup.SCOPES.split(","))
        self.assertEqual(got, {"boards:read", "boards:write", "pins:read", "pins:write"})
        self.assertFalse([s for s in got if "secret" in s], "비공개 스코프를 요청하고 있다")
        self.assertNotIn("user_accounts:read", got, "심사에 불필요한 스코프를 요청하고 있다")


class TestIndexNow(Base):
    """색인 통보. 네트워크 없이 대역으로만 검증한다."""

    def setUp(self):
        super().setUp()
        import indexnow
        self.ix = indexnow

    def test_설정이_켜져_있고_두_엔드포인트를_쓴다(self):
        c = common.cfg()["indexnow"]
        self.assertTrue(c["enabled"])
        self.assertIn("https://searchadvisor.naver.com/indexnow", c["endpoints"])
        self.assertTrue(any("indexnow.org" in e for e in c["endpoints"]))

    def test_구글_엔드포인트는_넣지_않는다(self):
        """구글은 IndexNow를 받지 않는다 — 넣어두면 매 실행마다 실패 로그만 쌓인다."""
        eps = " ".join(common.cfg()["indexnow"]["endpoints"])
        self.assertNotIn("google", eps.lower())

    def test_키가_있는_사이트는_규격에_맞는_형식이다(self):
        """키가 없는 사이트는 정상이다 — 아직 키 파일을 안 올린 사이트는 건너뛴다."""
        keyed = [s for s in common.cfg()["sites"] if s.get("indexnow_key")]
        self.assertTrue(keyed, "키를 가진 사이트가 하나도 없습니다")
        for s in keyed:
            self.assertRegex(s["indexnow_key"], r"^[0-9a-f-]{8,128}$",
                             f"{s['key']} 키 형식이 규격에 맞지 않습니다")

    def test_키_없는_사이트는_조용히_건너뛴다(self):
        """매일 도는 작업이라, 아직 준비 안 된 사이트가 로그를 오염시키면 안 된다."""
        site = dict(common.site_by_key("pickdam"))
        site.pop("indexnow_key", None)
        called = []
        real = self.ix.requests.get
        self.ix.requests.get = lambda *a, **k: called.append(1) or _Resp(200, {})
        try:
            ok, msg = self.ix.key_file_ok(site)
        finally:
            self.ix.requests.get = real
        self.assertFalse(ok)
        self.assertEqual(called, [], "키가 없는데 네트워크를 때렸다")

    def test_키_파일이_없으면_통보하지_않는다(self):
        """이게 없으면 키 파일을 안 올린 채 매일 403을 받는다."""
        site = common.site_by_key("pickdam")
        real = self.ix.requests.get
        self.ix.requests.get = lambda *a, **k: _Resp(404, {})
        try:
            ok, msg = self.ix.key_file_ok(site)
        finally:
            self.ix.requests.get = real
        self.assertFalse(ok)
        self.assertIn("404", msg)

    def test_키_파일_내용이_다르면_거부한다(self):
        site = common.site_by_key("pickdam")
        real = self.ix.requests.get
        r = _Resp(200, {})
        r.text = "다른값"
        self.ix.requests.get = lambda *a, **k: r
        try:
            ok, msg = self.ix.key_file_ok(site)
        finally:
            self.ix.requests.get = real
        self.assertFalse(ok)

    def test_본문에_host_key_keyLocation_urlList가_모두_들어간다(self):
        """하나라도 빠지면 422로 조용히 거절된다."""
        site = common.site_by_key("pickdam")
        sent = []
        real = self.ix.requests.post
        self.ix.requests.post = lambda ep, **k: (sent.append((ep, k.get("json"))), _Resp(200, {}))[1]
        try:
            n = self.ix.submit(site, ["https://pickdam.com/a/"], ["https://e1", "https://e2"])
        finally:
            self.ix.requests.post = real
        self.assertEqual(n, 2, "엔드포인트 두 곳 모두에 보내지 않았다")
        body = sent[0][1]
        self.assertEqual(body["host"], "pickdam.com")
        self.assertEqual(body["key"], site["indexnow_key"])
        self.assertIn(site["indexnow_key"] + ".txt", body["keyLocation"])
        self.assertEqual(body["urlList"], ["https://pickdam.com/a/"])

    def test_202도_성공으로_센다(self):
        """IndexNow는 202(접수됨)를 정상 응답으로 쓴다. 실패로 세면 기록이 안 남는다."""
        site = common.site_by_key("pickdam")
        real = self.ix.requests.post
        self.ix.requests.post = lambda ep, **k: _Resp(202, {})
        try:
            n = self.ix.submit(site, ["https://pickdam.com/a/"], ["https://e1"])
        finally:
            self.ix.requests.post = real
        self.assertEqual(n, 1)

    def test_이미_보낸_URL은_다시_보내지_않는다(self):
        common.save_json(self.ix.STATE, {"sent": ["https://pickdam.com/a/"]})
        site = common.site_by_key("pickdam")
        calls = []
        real_get, real_post = self.ix.requests.get, self.ix.requests.post
        keyr = _Resp(200, {})
        keyr.text = site["indexnow_key"]

        def fake_get(url, **k):
            if url.endswith(".txt"):
                return keyr
            r = _Resp(200, [{"link": "https://pickdam.com/a/"}, {"link": "https://pickdam.com/b/"}])
            return r

        self.ix.requests.get = fake_get
        self.ix.requests.post = lambda ep, **k: (calls.append(k.get("json")), _Resp(200, {}))[1]
        try:
            self.ix.run()
        finally:
            self.ix.requests.get, self.ix.requests.post = real_get, real_post
        urls = [u for c in calls for u in c["urlList"]]
        self.assertIn("https://pickdam.com/b/", urls)
        self.assertNotIn("https://pickdam.com/a/", urls, "이미 보낸 URL을 다시 보냈다")

    def test_거절당하면_기록하고_알린다(self):
        """조용한 실패가 6주를 삼킨 적이 있다(원더랜드 422, 8/31~10/12)."""
        site = common.site_by_key("pickdam")
        alerts = []
        real_get, real_post = self.ix.requests.get, self.ix.requests.post
        real_tg = common.telegram_msg
        keyr = _Resp(200, {})
        keyr.text = site["indexnow_key"]
        bad = _Resp(422, {})
        bad.text = "Invalid urls"
        self.ix.requests.get = lambda url, **k: (
            keyr if url.endswith(".txt") else _Resp(200, [{"link": "https://pickdam.com/z/"}]))
        self.ix.requests.post = lambda ep, **k: bad
        common.telegram_msg = lambda t: alerts.append(t)
        try:
            self.ix.run()
        finally:
            self.ix.requests.get, self.ix.requests.post = real_get, real_post
            common.telegram_msg = real_tg
        st = common.load_json(self.ix.STATE, {})
        self.assertIn("last_run", st, "거절 결과가 상태 파일에 남지 않았다")
        self.assertTrue(any(r["status"] == 422 for r in st["last_run"]["results"]))
        self.assertTrue(alerts, "거절당했는데 텔레그램 알림이 없다")
        self.assertIn("422", alerts[0])

    def test_성공해도_실행기록을_남긴다(self):
        site = common.site_by_key("pickdam")
        real_get, real_post = self.ix.requests.get, self.ix.requests.post
        keyr = _Resp(200, {})
        keyr.text = site["indexnow_key"]
        self.ix.requests.get = lambda url, **k: (
            keyr if url.endswith(".txt") else _Resp(200, [{"link": "https://pickdam.com/z/"}]))
        self.ix.requests.post = lambda ep, **k: _Resp(200, {})
        try:
            self.ix.run()
        finally:
            self.ix.requests.get, self.ix.requests.post = real_get, real_post
        st = common.load_json(self.ix.STATE, {})
        self.assertTrue(st.get("last_run", {}).get("results"))
        self.assertTrue(all(r["ok"] for r in st["last_run"]["results"]))

    def test_max_per_run을_넘기지_않는다(self):
        site = common.site_by_key("pickdam")
        cap = common.cfg()["indexnow"]["max_per_run"]
        many = [{"link": f"https://pickdam.com/p{i}/"} for i in range(cap + 10)]
        calls = []
        real_get, real_post = self.ix.requests.get, self.ix.requests.post
        keyr = _Resp(200, {})
        keyr.text = site["indexnow_key"]
        self.ix.requests.get = lambda url, **k: keyr if url.endswith(".txt") else _Resp(200, many)
        self.ix.requests.post = lambda ep, **k: (calls.append(k.get("json")), _Resp(200, {}))[1]
        try:
            self.ix.run()
        finally:
            self.ix.requests.get, self.ix.requests.post = real_get, real_post
        for c in calls:
            self.assertLessEqual(len(c["urlList"]), cap)


class TestLiveGuard(Base):
    """내려간 글로 핀을 만들지 않는다. 2026-09-15 실측 사고에서 나온 층."""

    def setUp(self):
        super().setUp()
        common.is_live = self.real_is_live      # 이 묶음만 진짜 가드를 검증한다
        common.page_meta = self.real_page_meta

    def test_200이_아니면_죽은_글로_본다(self):
        real = common.requests.head
        common.requests.head = lambda *a, **k: _Resp(404, {})
        try:
            self.assertFalse(common.is_live("https://pickdam.com/gone/"))
        finally:
            common.requests.head = real

    def test_200이면_살아있는_글이다(self):
        real = common.requests.head
        common.requests.head = lambda *a, **k: _Resp(200, {})
        try:
            self.assertTrue(common.is_live("https://pickdam.com/alive/"))
        finally:
            common.requests.head = real

    def test_HEAD를_막는_서버는_GET으로_다시_본다(self):
        """405를 죽은 글로 세면 멀쩡한 사이트가 통째로 막힌다."""
        real_h, real_g = common.requests.head, common.requests.get
        common.requests.head = lambda *a, **k: _Resp(405, {})
        common.requests.get = lambda *a, **k: _Resp(200, {})
        try:
            self.assertTrue(common.is_live("https://pickdam.com/no-head/"))
        finally:
            common.requests.head, common.requests.get = real_h, real_g

    def test_네트워크가_막히면_통과시킨다(self):
        """확인 못 했다는 이유로 정상 글을 막으면 파이프라인이 통째로 선다."""
        real = common.requests.head

        def boom(*a, **k):
            raise common.requests.RequestException("no egress")

        common.requests.head = boom
        try:
            self.assertTrue(common.is_live("https://pickdam.com/whatever/"))
        finally:
            common.requests.head = real

    def test_내려간_글은_핀을_만들지_않는다(self):
        """이게 없으면 404를 가리키는 핀이 보드에 올라간다(핀 #164 실측)."""
        import make_pin
        common.save_json("queue.json", {"items": [
            {"id": 901, "site": "pickdam", "title": "내려간 글", "excerpt": "x",
             "url": "https://pickdam.com/gone/", "date": "2026-09-01T00:00:00", "categories": []},
        ]})
        real = common.requests.get
        common.requests.get = lambda *a, **k: _Resp(404, {})
        try:
            made = make_pin.run(1)
        finally:
            common.requests.get = real
        self.assertEqual(made, [], "내려간 글로 핀을 만들었다")

class TestSeoCopy(Base):
    """핀 문구의 원천을 Rank Math 값으로 바꾼 층(2026-09-16 픽토 통보 → 10-11 반영)."""

    def setUp(self):
        super().setUp()
        common.page_meta = self.real_page_meta

    def _html(self, title, desc):
        r = _Resp(200, {})
        r.text = (f'<html><head><title>{title}</title>'
                  f'<meta name="description" content="{desc}"></head><body>x</body></html>')
        return r

    def test_라이브_HTML에서_제목과_설명을_읽는다(self):
        real = common.requests.get
        common.requests.get = lambda *a, **k: self._html("짧은 검색용 제목", "답이 앞에 오는 설명")
        try:
            m = common.page_meta("https://pickdam.com/a/")
        finally:
            common.requests.get = real
        self.assertTrue(m["ok"])
        self.assertEqual(m["title"], "짧은 검색용 제목")
        self.assertEqual(m["desc"], "답이 앞에 오는 설명")

    def test_HTML_엔티티를_푼다(self):
        """&amp;가 그대로 핀에 찍히면 사람이 쓴 글로 안 보인다."""
        real = common.requests.get
        common.requests.get = lambda *a, **k: self._html("A &amp; B", "3mm &lt; 틈새")
        try:
            m = common.page_meta("https://pickdam.com/a/")
        finally:
            common.requests.get = real
        self.assertEqual(m["title"], "A & B")
        self.assertIn("<", m["desc"])

    def test_폴백_문구가_SEO값을_우선한다(self):
        post = self.post()
        post["seo_title"] = "정수기 필터 교체 주기 3개월"
        post["seo_desc"] = "침전 필터만으로는 물맛이 안 돌아옵니다."
        c = make_pin.fallback_copy(post, common.site_by_key("pickdam"))
        self.assertEqual(c["title"], "정수기 필터 교체 주기 3개월")
        self.assertIn("침전 필터", c["description"])

    def test_SEO값이_없으면_기존_경로를_쓴다(self):
        """픽토가 아직 못 채운 글이 있어도 파이프라인이 서면 안 된다."""
        c = make_pin.fallback_copy(self.post(), common.site_by_key("pickdam"))
        self.assertTrue(c["title"])
        self.assertTrue(c["description"])

class TestAnswerBlock(Base):
    """답변 블록 생성. 마크토는 만들기만 하고 본문에는 넣지 않는다."""

    def setUp(self):
        super().setUp()
        import answer_block
        self.ab = answer_block
        self.real_body = self.ab.body_text
        self.ab.body_text = lambda url, limit=1800: ("본문입니다", {"title": "제목", "desc": "요약"})

    def tearDown(self):
        self.ab.body_text = self.real_body
        super().tearDown()

    def _posts(self, n):
        common.wp_posts = lambda site, **k: [self.post(pid=i, title=f"글 {i}") for i in range(1, n + 1)]

    def test_설정이_픽담만_대상으로_둔다(self):
        """원더랜드 본문은 S 소관이다 — 마크토가 블록을 만들 대상이 아니다."""
        self.assertEqual(common.cfg()["answer_block"]["sites"], ["pickdam"])

    def test_max_per_run을_넘기지_않는다(self):
        self._posts(20)
        real = common.llm_json
        common.llm_json = lambda p, **k: {"question": "질문?", "answer": "답.", "conditions": ""}
        try:
            blocks = self.ab.run()
        finally:
            common.llm_json = real
        self.assertLessEqual(len(blocks), common.cfg()["answer_block"]["max_per_run"])

    def test_답이_비면_버린다(self):
        """빈 블록을 본문 맨 위에 넣으면 글이 망가진다."""
        self._posts(3)
        real = common.llm_json
        common.llm_json = lambda p, **k: {"question": "질문?", "answer": "  "}
        try:
            blocks = self.ab.run()
        finally:
            common.llm_json = real
        self.assertEqual(blocks, {})

    def test_내려간_글은_건너뛴다(self):
        self._posts(2)
        self.ab.body_text = lambda url, limit=1800: (None, {"ok": False, "status": 404})
        blocks = self.ab.run()
        self.assertEqual(blocks, {})

    def test_LLM이_실패해도_나머지를_계속한다(self):
        """한 글의 실패가 그날 작업 전체를 멈추면 안 된다."""
        self._posts(3)
        calls = {"n": 0}
        real = common.llm_json

        def flaky(p, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("쿼터 초과")
            return {"question": "질문?", "answer": "답.", "conditions": "조건"}

        common.llm_json = flaky
        try:
            blocks = self.ab.run()
        finally:
            common.llm_json = real
        self.assertEqual(len(blocks), 2, "첫 글 실패 뒤 나머지를 포기했다")

    def test_마크다운_사본을_남긴다(self):
        """픽토가 그대로 보고 옮길 수 있어야 한다."""
        self._posts(1)
        real = common.llm_json
        common.llm_json = lambda p, **k: {"question": "몇 개월마다 갈아야 하나요?",
                                          "answer": "3개월입니다.", "conditions": "4인 가구 기준"}
        try:
            self.ab.run()
        finally:
            common.llm_json = real
        import io as _io
        md = _io.open(os.path.join(common.ROOT, "out", self.ab.OUT_MD), encoding="utf-8").read()
        self.assertIn("몇 개월마다 갈아야 하나요?", md)
        self.assertIn("4인 가구 기준", md)


class TestThreads(Base):
    """스레드 게시 — 네트워크 없이 조립 규칙과 토큰 수명 처리만 검증한다."""

    def setUp(self):
        super().setUp()
        import threads
        self.t = threads

    def test_본문은_500자를_넘지_않고_링크가_끝에_온다(self):
        site = {"key": "pickdam", "url": "https://pickdam.com",
                "utm": "utm_source=threads&utm_medium=social"}
        post = {"url": "https://pickdam.com/a/", "seo_desc": "가" * 900, "title": "제목"}
        out = self.t.compose(post, site)
        self.assertLessEqual(len(out), self.t.TEXT_MAX)
        # 링크는 반드시 **맨 끝** — 스레드는 본문 끝 링크에만 미리보기 카드를 붙인다.
        self.assertTrue(out.rstrip().endswith(
            "https://pickdam.com/a/?utm_source=threads&utm_medium=social"), out[-80:])
        self.assertIn("…", out, "잘렸으면 말줄임표가 있어야 한다")

    def test_설명이_없으면_요약_그다음_제목을_쓴다(self):
        site = {"key": "pickdam", "url": "https://pickdam.com", "utm": "x=1"}
        out = self.t.compose({"url": "https://pickdam.com/a/", "title": "제목만 있음"}, site)
        self.assertIn("제목만 있음", out)

    def test_토큰이_없으면_즉시_멈춘다(self):
        import os
        old = os.environ.pop("THREADS_TOKEN", None)
        try:
            with self.assertRaises(SystemExit):
                self.t.token()
        finally:
            if old is not None:
                os.environ["THREADS_TOKEN"] = old

    def test_갱신에_실패하면_거짓을_돌려준다(self):
        self.t.refresh = lambda tok=None: (None, None)
        self.assertFalse(self.t.rotate())

    def test_갱신값은_파일로_넘긴다_공개저장소라_커밋할_수_없다(self):
        import os, tempfile
        self.t.refresh = lambda tok=None: ("NEWTOKEN", 60 * 86400)
        d = tempfile.mkdtemp()
        p = os.path.join(d, "tok")
        self.assertTrue(self.t.rotate(p))
        self.assertEqual(io_open_read(p), "NEWTOKEN")

    def test_큐는_items_키를_쓴다_posts가_아니다(self):
        """2026-10-13 첫 시험 게시가 KeyError('posts')로 죽었다. collect.py 가 쓰는
        키는 'items' 다 — 이 테스트가 그 가정을 고정한다."""
        import json, os
        common = self.t.common
        with open(common.data_path("queue.json"), "w", encoding="utf-8") as f:
            json.dump({"built_at": "x", "items": []}, f)
        c = common.cfg()
        c.setdefault("threads", {})["enabled"] = True
        self.t.common.cfg = lambda *a, **k: c
        os.environ["THREADS_TOKEN"] = "T"
        self.assertEqual(self.t.run(), 0)      # 빈 큐 → 0건, 예외 없이

    def test_토큰_주인이_다르면_게시하지_않는다(self):
        """개인 계정에 픽담 글이 올라가는 사고는 되돌릴 수 없다 — 코드가 먼저 막는다."""
        self.t.me = lambda tok=None: ("999", "kyungwonkang0119")
        with self.assertRaises(SystemExit):
            self.t.user_id("TOK", expect="pickdam_home")

    def test_토큰_주인이_맞으면_통과한다(self):
        self.t.me = lambda tok=None: ("123", "pickdam_home")
        self.assertEqual(self.t.user_id("TOK", expect="pickdam_home"), "123")

    def test_만료가_가까우면_경고한다(self):
        sent = []
        self.t.refresh = lambda tok=None: ("NEWTOKEN", 3 * 86400)
        self.t.common.telegram_msg = lambda m: sent.append(m)
        self.t.rotate()
        self.assertTrue(sent and "만료" in sent[0])


def io_open_read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()

if __name__ == "__main__":
    unittest.main()


class TestChannels(Base):
    """채널별 on/off — 원더랜드가 스레드에는 올라가고 핀터레스트에는 안 올라가야 한다.

    이 분리를 못 해서 2026-10-14까지 **애드센스 심사 대상인 원더랜드가 모든 유입
    경로에서 빠져 있었다.** 되풀이를 막으려고 상수로 못 박는다.
    """

    def test_channels가_enabled보다_우선한다(self):
        s = {"key": "x", "enabled": False, "channels": {"pinterest": False, "threads": True}}
        self.assertFalse(common.site_on(s, "pinterest"))
        self.assertTrue(common.site_on(s, "threads"))

    def test_channels가_없으면_enabled를_따른다(self):
        self.assertTrue(common.site_on({"key": "x", "enabled": True}, "threads"))
        self.assertFalse(common.site_on({"key": "x", "enabled": False}, "threads"))

    def test_채널을_지정하지_않으면_어느_하나라도_켜져_있으면_켜짐(self):
        # 수집(collect)은 채널을 모른 채 돌기 때문에 이 규칙이 필요하다.
        s = {"key": "x", "enabled": False, "channels": {"pinterest": False, "threads": True}}
        self.assertTrue(common.site_on(s))
        off = {"key": "y", "enabled": False, "channels": {"pinterest": False, "threads": False}}
        self.assertFalse(common.site_on(off))

    def test_스레드_링크는_utm_source가_threads다(self):
        # 이걸 안 해서 스레드 글 4건이 utm_source=pinterest 로 나갔다(2026-10-14).
        s = common.site_by_key("pickdam")
        self.assertIn("utm_source=threads", common.with_utm("https://pickdam.com/a/", s, "threads"))
        self.assertNotIn("utm_source=pinterest",
                         common.with_utm("https://pickdam.com/a/", s, "threads"))

    def test_핀_링크의_utm은_그대로다(self):
        # 채널 인자를 안 주면 기존 동작이 1비트도 바뀌지 않아야 한다(pins.json 이력 보존).
        s = common.site_by_key("pickdam")
        self.assertEqual(common.with_utm("https://pickdam.com/a/", s),
                         "https://pickdam.com/a/?" + s["utm"])

    def test_스레드_게시는_채널이_꺼진_사이트를_건너뛴다(self):
        import threads
        c = {"threads": {"enabled": True, "per_run": 5, "sites": ["pickdam", "wontheland"]},
             "sites": [{"key": "pickdam", "enabled": True, "url": "https://pickdam.com",
                        "channels": {"threads": False}},
                       {"key": "wontheland", "enabled": False, "url": "https://wontheland.com",
                        "channels": {"threads": False}}]}
        common.save_json("queue.json", {"items": [
            {"id": 1, "site": "pickdam", "url": "https://pickdam.com/a/", "title": "ㄱ"},
            {"id": 2, "site": "wontheland", "url": "https://wontheland.com/b/", "title": "ㄴ"}]})
        os.environ["THREADS_TOKEN"] = "t"
        calls = []
        orig_cfg, orig_meta, orig_pub = common.cfg, common.page_meta, threads.publish_one
        common.cfg = lambda *a, **k: c
        common.page_meta = lambda u: {"ok": True, "title": "t", "desc": "d"}
        threads.publish_one = lambda *a, **k: calls.append(a) or "id"
        try:
            n = threads.run()
        finally:
            common.cfg, common.page_meta, threads.publish_one = orig_cfg, orig_meta, orig_pub
        self.assertEqual(n, 0, "채널이 꺼졌는데 게시됐다")
        self.assertEqual(calls, [])

    def test_사이트를_번갈아_올린다(self):
        import threads
        q = [{"site": "pickdam", "id": i} for i in range(1, 4)] + \
            [{"site": "wontheland", "id": i} for i in range(11, 13)]
        out = threads._roundrobin(q, ["wontheland", "pickdam"])
        # 원더랜드가 먼저, 그다음 번갈아. 하루 2건이면 양쪽에 각 1건이 간다.
        self.assertEqual([(i["site"], i["id"]) for i in out],
                         [("wontheland", 11), ("pickdam", 1),
                          ("wontheland", 12), ("pickdam", 2),
                          ("pickdam", 3)])

    def test_번갈아_꺼내도_글은_하나도_잃지_않는다(self):
        import threads
        q = [{"site": "a", "id": 1}, {"site": "b", "id": 2}, {"site": "c", "id": 3}]
        self.assertEqual(len(threads._roundrobin(q, [])), 3)

    def test_이미_올린_글이_앞을_막아도_사이트가_번갈아진다(self):
        """2026-10-19 회귀 고정 — 나흘 연속 한 사이트만 올라간 사고.

        큐의 픽담 앞머리가 전부 '이미 게시'일 때, 거르기 전에 번갈으면 그 자리들이
        빈 칸이 되어 per_run 이 작은 동안 픽담이 영영 안 나온다.
        """
        import threads
        c = {"threads": {"enabled": True, "per_run": 2,
                         "sites": ["wontheland", "pickdam"]},
             "sites": [{"key": "wontheland", "enabled": True, "url": "https://wontheland.com"},
                       {"key": "pickdam", "enabled": True, "url": "https://pickdam.com"}]}
        queue = [{"id": 2000 + i, "site": "wontheland",
                  "url": f"https://wontheland.com/{i}/", "title": "ㄱ"} for i in range(6)]
        queue += [{"id": 20 + i, "site": "pickdam",
                   "url": f"https://pickdam.com/{i}/", "title": "ㄴ"} for i in range(6)]
        # 픽담 앞 4편 + 원더랜드 앞 3편이 이미 올라가 있다 (10/18 실제 모양)
        common.save_json("queue.json", {"items": queue})
        common.save_json("threads.json", {"posts": (
            [{"site": "pickdam", "post_id": 20 + i, "thread_id": "x", "at": "t"} for i in range(4)]
            + [{"site": "wontheland", "post_id": 2000 + i, "thread_id": "x", "at": "t"}
               for i in range(3)])})
        os.environ["THREADS_TOKEN"] = "t"
        got = []
        orig_cfg, orig_meta, orig_pub, orig_uid = (
            common.cfg, common.page_meta, threads.publish_one, threads.user_id)
        common.cfg = lambda *a, **k: c
        common.page_meta = lambda u: {"ok": True, "title": "t", "desc": "d"}
        threads.user_id = lambda *a, **k: "uid"
        threads.publish_one = lambda *a, **k: "pid"
        try:
            threads.run()
            got = [(p["site"], p["post_id"]) for p in common.load_json("threads.json", {})["posts"]][7:]
        finally:
            (common.cfg, common.page_meta, threads.publish_one,
             threads.user_id) = orig_cfg, orig_meta, orig_pub, orig_uid
        self.assertEqual(len(got), 2)
        self.assertEqual({s for s, _ in got}, {"wontheland", "pickdam"},
                         f"두 사이트가 한 번씩 나와야 한다 — 실제: {got}")

    def test_데모핀은_보드가_있는_사이트의_최근_핀을_고른다(self):
        """2026-10-19 회귀 고정 — 녹화를 날릴 뻔한 조건.

        10/14에 원더랜드 핀을 켜면서 최근 핀이 전부 원더랜드가 됐는데, 옛 조건은
        '가장 최근 핀이 픽담이어야 한다'라서 데모 핀이 조용히 건너뛰어졌다.
        심사 영상에서 가장 중요한 장면이 안 찍힌다.
        """
        import oauth_setup
        common.save_json("pins.json", {"pins": [
            {"site": "pickdam", "post_id": 663, "pin_title": "픽담 글",
             "pin_desc": "d", "url": "https://pickdam.com/a/"},
            {"site": "wontheland", "post_id": 2582, "pin_title": "원더랜드 글",
             "pin_desc": "d", "url": "https://wontheland.com/b/"},
        ]})
        for site, pid in (("pickdam", 663), ("wontheland", 2582)):
            d = os.path.join(self.tmp, "dashboard", "pins")
            os.makedirs(d, exist_ok=True)
            open(os.path.join(d, f"pin_{site}_{pid}.png"), "wb").write(b"\x89PNG")
        sent = {}

        def fake_post(url, **kw):
            sent.update(kw.get("json") or {})
            return _Resp(201, {"id": "p1"})

        import requests as _rq
        orig = _rq.post
        _rq.post = fake_post
        try:
            # 계정에는 픽담 보드만 있다 — 원더랜드 보드는 아직 만들지 않았다.
            oauth_setup._demo_pin({"Authorization": "x"},
                                  [{"name": "픽담 살까 말까", "id": "B1"}], "")
        finally:
            _rq.post = orig
        self.assertEqual(sent.get("board_id"), "B1")
        self.assertEqual(sent.get("title"), "픽담 글",
                         "최근 핀이 원더랜드여도 픽담 보드에는 픽담 핀이 올라가야 한다")

class TestProductPost(Base):
    """상품 포스트 — 공개적으로 나가는 글이고 고지 문구가 법적 요건이라 상수로 못 박는다."""

    def setUp(self):
        super().setUp()
        import product_post
        self.pp = product_post

    def test_고지가_첫_줄이고_링크가_맨_끝이다(self):
        site = common.site_by_key("pickdam")
        out = self.pp.compose({"key": "문풍지", "name": "문풍지", "price_band": "5천~1만원"},
                              "https://pickdam.com/a/", site)
        self.assertTrue(out.startswith(self.pp.DISCLOSURE), out[:60])
        self.assertTrue(out.rstrip().endswith("utm_campaign=markto"), out[-60:])
        self.assertIn("utm_source=threads", out)

    def test_고지를_포함해_500자를_넘지_않는다(self):
        site = common.site_by_key("pickdam")
        out = self.pp.compose({"key": "x", "name": "제품", "note": "가" * 900},
                              "https://pickdam.com/a/", site)
        self.assertLessEqual(len(out), self.pp.TEXT_MAX)
        self.assertTrue(out.startswith(self.pp.DISCLOSURE))

    def test_글_설명이_있으면_그것을_본문으로_쓴다(self):
        # 제품명만 쓰면 모든 포스트가 똑같이 시작한다(2026-10-19 인사이트 실측).
        site = common.site_by_key("pickdam")
        out = self.pp.compose({"key": "x", "name": "비데 본체"},
                              "https://pickdam.com/a/", site,
                              "비데 방문설치비는 2만 5천~3만 3천 원입니다.")
        self.assertIn("2만 5천", out)
        self.assertNotIn("따져본 기준입니다", out)

    def test_match_낱말로_픽담_글을_찾는다(self):
        prod = {"key": "문풍지", "name": "문풍지", "match": ["문틈", "문풍지"]}
        posts = [{"id": 1, "title": "전기밥솥 고르는 법", "url": "u1"},
                 {"id": 2, "title": "현관문 문풍지 3mm 기준", "url": "u2"}]
        self.assertEqual(self.pp.find_post(prod, None, posts)["id"], 2)

    def test_못_찾으면_None이다(self):
        prod = {"key": "x", "name": "x", "match": ["없는낱말"]}
        self.assertIsNone(self.pp.find_post(prod, None, [{"id": 1, "title": "ㄱ", "url": "u"}]))

    def test_링크가_빈_제품은_제외된다(self):
        import requests as _rq
        orig = _rq.get
        _rq.get = lambda *a, **k: _Resp(200, {"products": [
            {"key": "a", "name": "A", "coupang_url": "https://link.coupang.com/a/x"},
            {"key": "b", "name": "B", "coupang_url": ""},
        ]})
        try:
            got = [p["key"] for p in self.pp.products("http://x")]
        finally:
            _rq.get = orig
        self.assertEqual(got, ["a"])

    def test_꺼져_있으면_올리지_않는다(self):
        orig = common.cfg
        common.cfg = lambda *a, **k: {"threads": {"product": {"enabled": False}}}
        try:
            self.assertEqual(self.pp.run(), 0)
        finally:
            common.cfg = orig

    def test_샌드박스_모드가_호스트를_바꾼다(self):
        """2026-10-30 회귀 고정 — 재녹화를 세 번째로 날린 이유.

        Trial 액세스로 프로덕션에 핀을 만들면 403 code 29 로 거절당한다.
        Trial 상태에서 핀을 만들 수 있는 곳은 샌드박스뿐이다.
        """
        import oauth_setup as o
        try:
            self.assertEqual(o.set_env(True), "https://api-sandbox.pinterest.com/v5")
            self.assertEqual(o.API, "https://api-sandbox.pinterest.com/v5")
            self.assertEqual(o.set_env(False), "https://api.pinterest.com/v5")
        finally:
            o.set_env(False)

    def test_샌드박스_보드_이름이_겹치면_다른_이름으로_만든다(self):
        """2026-10-30 회귀 고정 — 재녹화 4차를 멈춘 모순.

        샌드박스에서 GET /boards 는 0개인데 같은 이름 POST 는 code 58(이미 있음)을
        돌려준다. 원인을 몰라도 녹화는 끝까지 가야 한다.
        """
        import oauth_setup as o
        import requests as _rq
        calls = []

        def fake_get(url, **kw):
            return _Resp(200, {"items": []})

        def fake_post(url, **kw):
            name = (kw.get("json") or {}).get("name")
            calls.append(name)
            if name == "픽담 살까 말까":
                return _Resp(400, {"code": 58, "message": "You already have a board"})
            return _Resp(201, {"id": "B9", "name": name})

        og, op = _rq.get, _rq.post
        _rq.get, _rq.post = fake_get, fake_post
        o.set_env(True)
        try:
            boards, name = o._ensure_sandbox_board({"Authorization": "x"}, "픽담 살까 말까")
        finally:
            _rq.get, _rq.post = og, op
            o.set_env(False)
        self.assertEqual(boards[0]["id"], "B9")
        self.assertEqual(name, "픽담 살까 말까 (API 시연)")
        self.assertEqual(calls[0], "픽담 살까 말까", "먼저 원래 이름을 시도해야 한다")

    def test_샌드박스_목록에_보드가_있으면_만들지_않는다(self):
        import oauth_setup as o
        import requests as _rq
        og, op = _rq.get, _rq.post
        _rq.get = lambda *a, **k: _Resp(200, {"items": [{"id": "B1", "name": "기존"}]})
        _rq.post = lambda *a, **k: self.fail("이미 있는데 보드를 만들었다")
        o.set_env(True)
        try:
            boards, name = o._ensure_sandbox_board({"Authorization": "x"}, "픽담 살까 말까")
        finally:
            _rq.get, _rq.post = og, op
            o.set_env(False)
        self.assertEqual(boards[0]["id"], "B1")

    def test_샌드박스_보드_이름이_설정과_달라도_그_보드를_쓴다(self):
        """2026-10-30 5차 실패 회귀 고정.

        리허설이 '픽담 살까 말까 (API 시연)' 로 보드를 만들어 두자, 녹화 실행에서는
        목록이 비지 않아 보드 확정 단계가 건너뛰어졌고 _demo_pin 이 설정값
        '픽담 살까 말까' 를 정확히 찾다가 실패해 **핀 생성을 통째로 건너뛰었다**.
        내 수정이 만든 회귀였다.
        """
        import oauth_setup as o
        import requests as _rq
        op = _rq.post
        _rq.post = lambda *a, **k: self.fail("보드가 있는데 또 만들었다")
        o.set_env(True)
        try:
            boards, name = o._ensure_sandbox_board(
                {"Authorization": "x"}, "픽담 살까 말까",
                [{"id": "B9", "name": "픽담 살까 말까 (API 시연)"}])
        finally:
            _rq.post = op
            o.set_env(False)
        self.assertEqual(name, "픽담 살까 말까 (API 시연)")
        self.assertEqual(boards[0]["id"], "B9")

    def test_데모핀이_그_이름으로_보드를_찾는다(self):
        """위에서 확정한 이름이 _demo_pin 까지 그대로 전달되는지."""
        import oauth_setup as o
        import requests as _rq
        common.save_json("pins.json", {"pins": [
            {"site": "pickdam", "post_id": 1, "pin_title": "ㄱ", "pin_desc": "d",
             "url": "https://pickdam.com/a/"}]})
        d = os.path.join(self.tmp, "dashboard", "pins")
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "pin_pickdam_1.png"), "wb").write(b"\x89PNG")
        sent = {}
        op = _rq.post
        _rq.post = lambda u, **k: (sent.update(k.get("json") or {}), _Resp(201, {"id": "p1"}))[1]
        try:
            o._demo_pin({"Authorization": "x"},
                        [{"id": "B9", "name": "픽담 살까 말까 (API 시연)"}],
                        "픽담 살까 말까 (API 시연)")
        finally:
            _rq.post = op
        self.assertEqual(sent.get("board_id"), "B9", "이름이 넘어왔는데 핀을 건너뛰었다")


class TestPermalink(Base):
    """게시 주소 — 숫자 id 만 적어 두면 사람이 글을 찾지 못한다(2026-11-01)."""

    def test_주소를_물어서_장부에_같이_적는다(self):
        import threads
        import requests as _rq
        og = _rq.get
        _rq.get = lambda u, **k: _Resp(200, {"permalink": "https://www.threads.net/@p/post/AB1"})
        try:
            self.assertEqual(threads.permalink("1234", "tok"),
                             "https://www.threads.net/@p/post/AB1")
        finally:
            _rq.get = og

    def test_주소_조회가_실패해도_None만_돌려준다(self):
        """게시는 이미 끝났다. 주소 때문에 흐름이 죽으면 안 된다."""
        import threads
        import requests as _rq
        og = _rq.get
        _rq.get = lambda u, **k: _Resp(400, {"error": "no"})
        try:
            self.assertIsNone(threads.permalink("1234", "tok"))
        finally:
            _rq.get = og


class TestProductDuplicateLink(Base):
    """같은 글을 한 회차에 두 번 보내지 않는다.

    2026-11-01 실측: 「비데 본체」와 「비데 설치 부자재」가 같은 match 낱말로 같은 글
    (#697)을 집어, 같은 주소 2건이 연달아 나갔다.
    """

    def _stub(self, pp, threads, sent):
        threads.token = lambda: "tok"
        threads.user_id = lambda t=None, e=None: "u1"
        threads.permalink = lambda pid, tok=None: None
        threads.publish_one = lambda text, t=None, u=None: (
            sent.append(text), f"T{len(sent)}")[1]
        pp.products = lambda url=None: [
            {"key": "비데", "name": "비데 본체", "coupang_url": "c",
             "match": ["비데"]},
            {"key": "비데공구", "name": "비데 부자재", "coupang_url": "c",
             "match": ["비데"]},
            {"key": "문풍지", "name": "문풍지", "coupang_url": "c",
             "match": ["문풍지"]},
        ]
        common.wp_posts = lambda site, per_page=50, pages=1: [
            {"id": 697, "title": "비데 분기밸브 누수 점검",
             "url": "https://pickdam.com/bidet/"},
            {"id": 90, "title": "현관문 문풍지 기준",
             "url": "https://pickdam.com/door/"},
        ]

    def test_같은_글이면_다음_제품으로_넘어간다(self):
        import product_post as pp
        import threads
        og = (pp.products, threads.token, threads.user_id,
              threads.publish_one, threads.permalink)
        sent = []
        try:
            self._stub(pp, threads, sent)
            n = pp.run(limit=2)
        finally:
            (pp.products, threads.token, threads.user_id,
             threads.publish_one, threads.permalink) = og
        links = [p["link"] for p in common.load_json(pp.STATE, {"posts": []})["posts"]]
        self.assertEqual(n, 2, "2건을 채우지 못했다")
        self.assertEqual(len(set(links)), 2, f"같은 주소가 두 번 나갔다: {links}")
        self.assertIn("https://pickdam.com/door/", "".join(links),
                      "중복을 건너뛴 자리를 다음 제품으로 채우지 않았다")


class TestSiteShare(Base):
    """사이트별 최소 몫 — 큐 순서가 아니라 몫으로 가른다 (2026-11-10 F 승인).

    근거(실측): 11/3~11/9 핀 14건이 전부 원더랜드였다. 원더랜드가 하루 2편 발행하며
    큐 앞단을 차지해 픽담이 밀렸고, 픽담은 쿠팡 수수료 경로라 핀이 멈추면 B경로 유입도
    같이 멈춘다. 이 테스트가 그 회귀를 고정한다.
    """

    def _queue(self, pickdam_ids=(), wontheland_ids=()):
        # 원더랜드를 **앞에** 둔다 — 실제 사고 상황의 재현이다.
        items = [self.post(i, site="wontheland") for i in wontheland_ids]
        items += [self.post(i, site="pickdam") for i in pickdam_ids]
        common.save_json("queue.json", {"items": items})

    def test_큐_앞단이_전부_원더랜드여도_픽담이_한_건_들어간다(self):
        self._queue(pickdam_ids=(901, 902), wontheland_ids=(801, 802, 803, 804))
        made = make_pin.run(2, dry=False)
        sites = [m["site"] for m in made]
        self.assertEqual(len(made), 2)
        self.assertIn("pickdam", sites)
        self.assertIn("wontheland", sites)

    def test_픽담_큐가_비면_원더랜드로_채운다(self):
        # 몫을 지키려고 핀을 굶기지는 않는다.
        self._queue(pickdam_ids=(), wontheland_ids=(801, 802, 803))
        made = make_pin.run(2, dry=False)
        self.assertEqual(len(made), 2)
        self.assertEqual({m["site"] for m in made}, {"wontheland"})

    def test_이미_핀이_있는_픽담_글은_몫을_소비하지_않는다(self):
        # 「앞쪽 N개를 픽담으로 정렬」 방식이 틀리는 지점이다 — 첫 픽담 글이 걸러지면
        # 몫이 조용히 원더랜드로 넘어간다. 1단 통과는 큐를 끝까지 내려가야 한다.
        self._queue(pickdam_ids=(901, 902), wontheland_ids=(801, 802, 803))
        # sent=True 가 「이미 내보낸 글」의 표시다. 12/04 코드리뷰 P0 #1 수정으로
        # **실패 기록(sent=False)은 더 이상 재시도를 막지 않는다** — 그래서 이 대역도
        # 성공 기록이어야 「이미 핀이 있다」는 뜻이 된다.
        common.save_json("pins.json", {"pins": [
            {"site": "pickdam", "post_id": 901, "made_at": "2026-01-01T00:00:00",
             "sent": True}]})
        made = make_pin.run(2, dry=False)
        self.assertIn("pickdam", [m["site"] for m in made])
        self.assertIn(902, [m["post_id"] for m in made])

    def test_실패한_글은_다음_실행에서_다시_시도된다(self):
        """12/04 코드리뷰 P0 #1. done_ids 가 성공·실패를 가리지 않아, 한 번 전송에
        실패한 글은 **영구히 다시 시도되지 않았다.** 보낸 적이 있는 글만 끝난 것으로 친다."""
        self._queue(pickdam_ids=(901,), wontheland_ids=())
        common.save_json("pins.json", {"pins": [
            {"site": "pickdam", "post_id": 901, "made_at": "2026-01-01T00:00:00",
             "sent": False}]})
        made = make_pin.run(1, dry=False)
        self.assertEqual([m["post_id"] for m in made], [901],
                         "실패 기록은 재시도를 막지 않아야 합니다")

    def test_몫이_per_run을_넘기지_않는다(self):
        self._queue(pickdam_ids=(901, 902, 903), wontheland_ids=(801, 802))
        self.assertEqual(len(make_pin.run(1, dry=False)), 1)


class TestProductLinkOnlyPosts(Base):
    """상품 포스트 링크는 **픽담 개별 글 URL만** (2026-11-13 F 지시 · 로드맵 v4).

    실측 배경: 11/11 가습기·11/12 김치통이 `/kok/` 모아보기로 나갔다(누적 3건).
    모아보기에는 그 제품을 사도 되는지 판단할 근거가 없어 눌러도 얻는 게 없고,
    같은 랜딩으로 반복 들어가는 링크는 메타가 스팸 신호로 본다. 쿠팡 최종승인이
    누적 판매금액 15만 원이라 픽담 글로 보내는 쪽이 수수료 경로에 직접 붙는다.
    """

    def setUp(self):
        super().setUp()
        import product_post
        import threads
        self.pp, self.th = product_post, threads
        self.published = []
        self._orig = (product_post.products, common.wp_posts,
                      threads.token, threads.user_id,
                      threads.publish_one, threads.permalink)
        threads.token = lambda: "T"
        # 12/04 코드리뷰 P0 #5 — product_post 는 expect_username 을 넘겨야 한다.
        # 대역이 그 인자를 받도록 하고, 실제로 넘어오는지 아래 테스트가 확인한다.
        self.uid_calls = []
        threads.user_id = lambda tok, expect=None: (self.uid_calls.append(expect), "U")[1]
        threads.permalink = lambda pid, tok=None: f"https://threads.com/p/{pid}"

        def fake_publish(text, tok, uid):
            self.published.append(text)
            return f"id{len(self.published)}"
        threads.publish_one = fake_publish

    def tearDown(self):
        (self.pp.products, common.wp_posts, self.th.token, self.th.user_id,
         self.th.publish_one, self.th.permalink) = self._orig
        super().tearDown()

    def _prod(self, key, match):
        return {"key": key, "name": key, "match": match,
                "coupang_url": "https://link.coupang.com/a/x"}

    def test_글이_없는_제품은_모아보기로_보내지_않고_건너뛴다(self):
        self.pp.products = lambda url=None: [self._prod("가습기", ["가습기"])]
        common.wp_posts = lambda site, **kw: [
            {"id": 1, "title": "전기장판 고르는 기준", "url": "https://pickdam.com/blanket/"}]
        n = self.pp.run(2)
        self.assertEqual(n, 0, "글이 없으면 한 건도 올리지 않는다")
        self.assertEqual(self.published, [], "모아보기 링크로라도 올려서는 안 된다")

    def test_상품_포스트도_게시_계정을_검증한다(self):
        """12/04 코드리뷰 P0 #5. threads.py 의 일반 게시 경로는 expect_username 으로
        토큰 주인을 확인하는데 product_post.py 만 빠져 있었다. 토큰을 잘못 받으면
        **개인 계정에 제휴 글이 올라간다** — 되돌릴 수 없는 사고라 코드가 먼저 막는다."""
        self.pp.run(1)
        want = (common.cfg().get("threads") or {}).get("expect_username")
        self.assertTrue(self.uid_calls, "user_id 가 불리지 않았습니다")
        self.assertEqual(self.uid_calls[0], want,
                         f"expect_username({want!r}) 을 넘겨야 합니다 — 실제 {self.uid_calls[0]!r}")

    def test_나간_링크에는_kok이_없다(self):
        self.pp.products = lambda url=None: [self._prod("가습기", ["가습기"]),
                                             self._prod("전기장판", ["전기장판"])]
        common.wp_posts = lambda site, **kw: [
            {"id": 7, "title": "원룸 전기장판 전자파·물세탁",
             "url": "https://pickdam.com/blanket/"}]
        self.pp.run(2)
        self.assertEqual(len(self.published), 1, "글이 있는 제품만 나간다")
        for text in self.published:
            self.assertNotIn("/kok/", text)
            self.assertIn("pickdam.com/blanket/", text)

    def test_건너뛴_제품이_글_요청_목록에_남는다(self):
        # 상한 미달을 조용히 넘기지 않는다 — 픽토에 줄 「다음에 쓸 글」 목록이 된다.
        self.pp.products = lambda url=None: [self._prod("가습기", ["가습기"]),
                                             self._prod("김치통", ["김치통"])]
        common.wp_posts = lambda site, **kw: []
        self.pp.run(2)
        st = common.load_json(self.pp.STATE, {})
        keys = [x["key"] for x in (st.get("need_post") or {}).get("items", [])]
        self.assertEqual(sorted(keys), ["가습기", "김치통"])


class TestBoardAutoCreate(Base):
    """보드가 없으면 만든다 (2026-11-23).

    Standard 승인 직후 계정에 「원더랜드 생활정보」 보드가 없었다(실측). 최근 14일 핀 28건 중
    21건이 원더랜드라, 사람에게 떠넘겼으면 첫날 아침이 통째로 날아갔다.
    """

    def setUp(self):
        super().setUp()
        import publish
        # 토큰을 받으러 가지 않도록 헤더만 대역으로. 이 테스트가 보는 것은 보드 선택 로직이다.
        self._pub = publish
        self._orig_headers = publish._headers
        publish._headers = lambda json_body=False: {"Authorization": "Bearer test"}

    def tearDown(self):
        self._pub._headers = self._orig_headers
        super().tearDown()

    def _site(self):
        return {"key": "wontheland", "board": "원더랜드 생활정보", "tagline": "오늘 필요한 생활정보"}

    def test_이름이_같은_보드가_있으면_만들지_않는다(self):
        import publish, requests as _rq
        og, op = _rq.get, _rq.post
        _rq.get = lambda *a, **k: _Resp(200, {"items": [{"id": "B1", "name": "원더랜드 생활정보"}]})
        _rq.post = lambda *a, **k: self.fail("이미 있는데 보드를 만들었다")
        try:
            self.assertEqual(publish.find_board_id(self._site(), common.cfg()), "B1")
        finally:
            _rq.get, _rq.post = og, op

    def test_없으면_만들고_그_id를_쓴다(self):
        import publish, requests as _rq
        sent = {}
        og, op = _rq.get, _rq.post
        _rq.get = lambda *a, **k: _Resp(200, {"items": [{"id": "B9", "name": "픽담 살까 말까"}]})

        def fake_post(url, **kw):
            sent.update(kw.get("json") or {})
            return _Resp(201, {"id": "NEW1"})
        _rq.post = fake_post
        try:
            self.assertEqual(publish.find_board_id(self._site(), common.cfg()), "NEW1")
        finally:
            _rq.get, _rq.post = og, op
        self.assertEqual(sent.get("name"), "원더랜드 생활정보")
        self.assertEqual(sent.get("privacy"), "PUBLIC")

    def test_만들기도_실패하면_RuntimeError로_알린다(self):
        # make_pin 이 이걸 받아 그 사이트만 건너뛴다(TestAccessTier 참고).
        import publish, requests as _rq
        og, op = _rq.get, _rq.post
        _rq.get = lambda *a, **k: _Resp(200, {"items": []})
        _rq.post = lambda *a, **k: _Resp(403, {"message": "forbidden"})
        try:
            with self.assertRaises(RuntimeError):
                publish.find_board_id(self._site(), common.cfg())
        finally:
            _rq.get, _rq.post = og, op
