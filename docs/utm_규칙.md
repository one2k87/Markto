# 링크 UTM 규칙 (마크토, 2026-12-14)

> 요청: 로드맵 v6 / README_core 「요일제 v4」 — 「주 1회 `dash.inflow_weekly` 기록 + 링크 UTM 규칙 1장」.
> 목적: **G1(벼림) 출시 때 경로별 유입을 보는 기준선.** 지금 규칙을 글로 박아 둬야 1월에 비교가 됩니다.

## 1. 한 줄 규칙
마크토가 바깥으로 내보내는 모든 링크에는 **`utm_source=<채널>&utm_medium=social&utm_campaign=markto`** 를 붙인다.
`utm_source` 는 **실제로 나간 채널 이름**이어야 한다. 사이트 설정값을 그대로 쓰면 안 된다.

## 2. 채널별 값
| 채널 | utm_source | utm_medium | utm_campaign |
|---|---|---|---|
| 핀터레스트 | `pinterest` | `social` | `markto` |
| 스레드(글 유통) | `threads` | `social` | `markto` |
| 스레드(쿠팡 상품 포스트) | `threads` | `social` | `markto` |
| (앞으로) 유튜브 설명·댓글 | `youtube` | `social` | `markto` |

## 3. 코드에서 지키는 곳
- `common.with_utm(url, site, channel=None)` — `channel` 을 주면 `utm_source` 를 그 값으로 바꾼다.
- 사이트별 기본 UTM 은 `markto.json` 의 `sites[].utm`.

## 4. 이 규칙이 생긴 이유 (되풀이 금지)
**2026-10-14까지 나간 스레드 글 4건이 `utm_source=pinterest` 로 나갔다.** 사이트 기본값을 그대로 쓴 탓이다.
GA4에서 스레드 유입이 핀터레스트로 잡혀, 「비구글 유입 300+/월」 관문을 채널별로 쪼갤 수 없게 되는
**조용한 오염**이었다. 그래서 `channel` 인자가 생겼고, 지금은 `with_utm` 이 강제한다.

## 5. 측정 방법 (주 1회, 월요일)
1. GA4 → 보고서 → 획득 → **트래픽 획득**, 표 측정기준을 **「세션 소스」**로 바꾼다.
2. 기간은 **지난주 월~일**.
3. 사이트별로 `dash.inflow_weekly` 에 넣는다 — 칸: `week`(그 주 월요일), `site`, `source`, `sessions`, `note`.
4. 네이버는 `m.search.naver.com` 과 `naver` 가 따로 잡히므로 **합산해서 `naver` 한 줄**로 넣고, 원래 값은 `note` 에 적는다.
5. 핀터레스트·스레드는 **0이어도 0으로 넣는다.** 빠지면 「안 쟀다」와 「유입이 없었다」를 구분할 수 없다.

### GA4 바로가기 (주소에 기간·측정기준이 박혀 있어 클릭 없이 열린다)
- 원더랜드: `https://analytics.google.com/analytics/web/?authuser=0#/p547343522/reports/explorer?params=_u..nav%3Dmaui%26_u.date00%3DYYYYMMDD%26_u.date01%3DYYYYMMDD%26_r.explorerCard..seldim%3D%5B%22sessionSource%22%5D&r=lifecycle-traffic-acquisition-v2`
- 픽담: 같은 주소에서 `p547343522` → `p553498378`
- ⚠️ **`?authuser=0` 입니다.** 문서에 오래 적혀 있던 `?authuser=1` 은 지금 크롬에서 빈 계정으로 열립니다(12/14 실측).

## 6. 아직 UTM이 없는 경로
- 픽담·원더랜드 **글 본문 안의 유튜브 임베드** — 임베드는 UTM을 못 붙인다. 유튜브 쪽 유입은 유튜브 스튜디오의 「외부 소스」로 본다.
- 리트리뷰 영상 **고정 댓글의 쿠팡 링크** — 쿠팡 파트너스 채널 아이디(`retrieview`)로 나뉘므로 UTM 불필요.
