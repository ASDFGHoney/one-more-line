# One More Line 디자인

## 무드

맥 속에 숨겨진 우주다. 깊은 남색에 가까운 검정 위에 아무도 몰랐던 먼지가 떠 있고, 그 가운데 필요한 먼지만 궤도를 그리며 감겨 들어 별 하나에 붙는다. 별은 지원자다. 빛은 은빛과 옅은 푸른빛 한 가지뿐이고, 한 화면에서 빛나는 것은 하나만 둔다. 선은 금속 수평선처럼 가늘고 가운데가 가장 밝다. 네온, 무지개 그라데이션, 두꺼운 유리 효과는 쓰지 않는다. 지원자 앱은 그 우주의 안쪽(어둡고 사적인 면)이고, 채용 담당자 웹은 같은 별빛이 닿은 바깥쪽(차가운 흰 종이와 남색 잉크)이다. 이력서는 두 면 모두에서 가장 밝은 종이로 놓인다. 이력서가 별의 몸이고, 수정 제안은 그 별에 붙으러 오는 먼지다.

한 줄로: **어두운 금속 수평선 위, 먼지가 감겨 붙어 밝아지는 별 하나.**

## 파일

| 파일 | 쓰임 |
| --- | --- |
| `cosmos.js` | 오프닝 로딩. Canvas 2D, 의존성 없음, 네트워크 없음 |
| `theme.css` | 토큰(CSS 변수), 공통 부품(`oml-*`), 기존 화면에 입히는 층 |
| `icon.svg`, `icon-1024.png` | 앱 아이콘. `.icns`는 PNG에서 만든다 |
| `demo.html` | 로딩 두 가지와 모든 부품을 한 장에서 본다. 파일로 바로 열린다 |

## 오프닝 로딩 (`cosmos.js`)

```html
<script src="/brand/cosmos.js"></script>
```

```js
const c = OneMoreLineCosmos.mount(element, { mode: 'first-run' });   // 또는 'open'
c.addSource({ id: 'sessions', label: '코딩 에이전트 세션', role: '몰랐던 기록' });
c.resolveSource('sessions', { big: '세션 1,531개', sub: '대화 19,033턴 · 2026-07-03 ~ 12-10' });
c.skipSource('mail', { big: '연결 안 됨', sub: '나중에 연결할 수 있습니다' });
c.setStatus('기록 찾기를 마쳤습니다');
await c.finish({ status: '이 맥에 이만큼 남아 있었습니다' });
await c.exit();     // 장면이 0.5초 동안 걷힌다
c.destroy();        // 캔버스·관찰자·타이머를 모두 정리한다
```

| 호출 | 하는 일 |
| --- | --- |
| `mount(el, opts)` | `el` 안을 가득 채운다. `el`이 `document.body`면 화면 전체에 고정된다. `el`의 `position`이 `static`이면 `relative`로 바꿨다가 `destroy()`에서 되돌린다 |
| `addSource({id, label, role})` | 먼지 무리 하나가 떠올라 궤도를 돈다. 수평선 아래에 그 출처의 칸이 생기고 가는 줄이 깜박인다 |
| `resolveSource(id, {big, sub, role, label})` | 그 무리가 나선으로 감겨 별에 붙는다. 첫 먼지가 닿을 때 `big`의 숫자가 0에서 올라오고, 칸 위의 줄이 끝까지 그어진다. 별 둘레에 고리 하나가 남는다 |
| `skipSource(id, {big, sub})` | 찾지 못한 출처. 무리가 흩어지고 칸은 흐리게 남는다 |
| `setStatus(text)` | 수평선 바로 아래 한 줄을 바꾼다 |
| `setAction({label, onClick})` | 다음으로 넘어가는 주 단추 하나를 장면 안에 띄운다. `setAction(null)`로 지운다 |
| `finish({status, exit})` | 붙는 중인 먼지가 다 닿으면 별이 가장 밝아진다. 끝나면 Promise가 풀린다. `exit` 기본값은 `open`에서 `true`(스스로 걷힌다), `first-run`에서 `false`(가장 밝은 채로 머문다) |
| `exit()` | 장면을 걷어 낸다. Promise |
| `destroy()` | 정리. 언제 불러도 된다 |

옵션: `mode`, `status`(처음 한 줄), `brand`(워드마크 글자), `seed`, `dprMax`(기본 2), `reducedMotion`(`true`/`false`, 기본은 시스템 설정), `hud`(`'full'` 기본 · `'brand'` 워드마크만 · `false` 글자 없음), `grain`(`false`면 필름 입자를 끈다), `manual`(`true`면 스스로 돌지 않고 `c.advance(dt)`로 한 프레임씩 넘긴다. `scripts/export_hero.mjs`가 쓴다).

- **첫 구동(`first-run`)**: `/api/setup/scan`을 출처마다 부르기 직전에 `addSource`, 응답이 오면 `found`일 때 `resolveSource(id, {big: r.big, sub: r.sub})`, 아니면 `skipSource(id, {big: '연결 안 됨', sub: r.detail})`, 다 돌면 `finish()`. 이어서 `setAction`으로 "기록 고르러 가기" 단추를 띄우거나 `exit()` 뒤에 기존 화면을 보여 준다. 숫자는 첫 먼지가 별에 닿을 때(부른 뒤 2초 남짓) 올라온다. `addSource` 직후에 `resolveSource`를 불러도 된다(무리가 궤도에 자리를 잡은 뒤 끌려 든다).
- **평소 실행(`open`)**: `const c = OneMoreLineCosmos.mount(document.body, {mode: 'open'}); c.finish().then(() => c.destroy())`. 약 2초 뒤 스스로 걷힌다(기계가 바빠 프레임이 밀려도 벽시계 기준으로 끝낸다). 화면은 그 밑에 미리 그려 두면 걷히면서 드러난다.
- **움직임 줄이기**: `prefers-reduced-motion`이면 애니메이션 없이 상태가 바뀔 때만 다시 그린다(무리는 멈춘 띠로 보이고, 붙으면 사라지고 별이 밝아진다).
- **성능**: 탭이 가려지면 멈춘다. 가려진 채로도 `finish()`의 Promise는 풀린다(`open` 2.6초, `first-run` 6.5초 안). 프레임이 계속 밀리면 해상도를 한 단계씩(2 → 1.5 → 1) 낮춘다. 그리는 픽셀은 650만 개에서 묶는다.
- 글자는 캔버스가 아니라 DOM이라 `theme.css`의 글꼴 변수(`--oml-font-sans`, `--oml-font-display`)를 따른다. `theme.css` 없이도 돈다.

## 토큰

모든 값은 `theme.css` 맨 위에 CSS 변수로 있다. 면은 속성 하나로 가른다.

```html
<html lang="ko" data-surface="applicant">   <!-- 지원자 앱 -->
<html lang="ko" data-surface="recruiter">   <!-- 채용 담당자 웹 -->
```

### 색

| 토큰 | 지원자 앱 | 채용 담당자 웹 | 쓰임 |
| --- | --- | --- | --- |
| `--oml-bg-0` | `#010206` | `#E6EAF2` | 가장 깊은 바탕 |
| `--oml-bg-1` | `#05070D` | `#F3F5F9` | 화면 바탕 |
| `--oml-bg-2` | `#0A0E18` | `#FAFBFD` | 한 층 올라온 구역 |
| `--oml-surface-1` | `#0E1320` | `#FFFFFF` | 카드 |
| `--oml-surface-2` | `#141A2A` | `#F6F8FB` | 카드 안의 카드, 입력 |
| `--oml-surface-3` | `#1B2236` | `#EDF1F7` | 올려놓았을 때 |
| `--oml-line-1` / `-2` / `-3` | 푸른 흰색 10% / 18% / 36% | 남색 10% / 18% / 46% | 선. `-3`은 금속 수평선 |
| `--oml-text-1` | `#EEF2FB` (17:1) | `#0B1020` (17:1) | 본문 |
| `--oml-text-2` | `#B4BED4` (10:1) | `#3A4560` (9:1) | 보조 |
| `--oml-text-3` | `#8793AD` (6:1) | `#5A6680` (5.4:1) | 설명·메타 |
| `--oml-accent` | `#A9C4FF` | `#2747A6` | 별빛. 강조, 주 단추, 고른 것 |
| `--oml-accent-strong` | `#D6E4FF` | `#1A3382` | 더 센 강조 |
| `--oml-accent-ink` | `#060A14` | `#FFFFFF` | 강조색 위의 글자 |
| `--oml-ok` / `--oml-warn` / `--oml-danger` / `--oml-neutral` | `#7FD6B2` / `#E8C07A` / `#F09A8C` / `#9AA6C0` | `#17694A` / `#865509` / `#A33A2B` / `#4C5872` | 상태색. 각각 `-dim`(옅은 바탕)이 있다 |
| `--oml-paper` / `--oml-paper-ink` / `--oml-paper-ink-2` | `#EEF1F7` / `#10141F` / `#48526A` | 같음 | 이력서 종이와 그 위의 글자 |
| `--oml-paper-add` / `--oml-paper-add-bg` | `#2747A6` / 9% | 같음 | 더해질 문장 |

대비는 같은 면의 바탕·표면 위에서 잰 값이다. 본문에는 `text-1`·`text-2`만, `text-3`은 설명과 메타에만 쓴다.

### 글꼴

```html
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans+KR:wght@300;400;500;600&family=Instrument+Serif:ital@0;1&family=Noto+Serif+KR:wght@300;400;600&display=swap" rel="stylesheet">
```

| 토큰 | 글꼴 | 오프라인 대체 | 쓰임 |
| --- | --- | --- | --- |
| `--oml-font-sans` | IBM Plex Sans KR | Apple SD Gothic Neo | 본문, 화면 글자 |
| `--oml-font-display` | Instrument Serif + Noto Serif KR | Nanum Myeongjo, Georgia | 워드마크, 화면 제목 |
| `--oml-font-serif` | Noto Serif KR | Nanum Myeongjo | 인용, 이력서 제목 |
| `--oml-font-mono` | IBM Plex Mono | SF Mono, Menlo | 대화 번호, 날짜, 점수 |

`theme.css`는 글꼴을 직접 불러오지 않는다. 링크가 실패해도 화면이 멈추지 않고 시스템 글꼴로 내려간다.

### 크기·간격·모서리·빛

| 종류 | 토큰 |
| --- | --- |
| 글자 크기 | `--oml-fs-micro` 11 · `-xs` 12 · `-sm` 13 · `-base` 14 · `-md` 16 · `-lg` 20 · `-xl` 26 · `-2xl` 34 · `-3xl` 48 |
| 줄 높이 | `--oml-lh-tight` 1.25 · `-base` 1.6 · `-read` 1.78(긴 글) |
| 간격 | `--oml-sp-1` 4 · `-2` 8 · `-3` 12 · `-4` 16 · `-5` 24 · `-6` 32 · `-7` 48 · `-8` 72 |
| 모서리 | `--oml-r-1` 4 · `-2` 8 · `-3` 12 · `-pill` |
| 그림자 | `--oml-shadow-1`(카드) · `--oml-shadow-2`(떠 있는 것) |
| 빛 번짐 | `--oml-glow-1`(주 단추에 올렸을 때) · `--oml-glow-2`(화면에서 단 하나의 주인공) |
| 초점 | `--oml-focus` (`box-shadow`로 쓴다) |
| 움직임 | `--oml-ease` · `--oml-t-fast` 160ms · `-base` 320ms · `-slow` 700ms |

## 부품 (`theme.css` 2절, `oml-*`)

새로 만드는 화면은 이 부품을 쓴다. `demo.html`에 모두 그려져 있다.

| 부품 | 클래스·속성 | 비고 |
| --- | --- | --- |
| 바탕 | `[data-surface]` | 바탕·글자색·글꼴·14px/1.6·`word-break: keep-all`. `<html>`이나 아무 감싸는 요소에 단다 |
| 글 | `.oml-display`(세리프 제목) `.oml-h1` `.oml-h2` `.oml-eyebrow`(11px 자간 넓은 꼬리표) `.oml-lead` `.oml-muted` `.oml-mono` `.oml-num` | |
| 단추 | `.oml-btn` + `--primary` `--ghost` `--quiet` `--sm`(28px) `--lg`(44px) | 주 단추는 화면에 하나. 올리면 `--oml-glow-1` |
| 입력 | `.oml-input` `.oml-textarea` `.oml-field`(`__label` `__hint`) `.oml-ask`(입력+단추 한 줄) | |
| 카드 | `.oml-card` `.oml-card--raised` | |
| 수평선 | `.oml-horizon` `.oml-horizon--lit` | 가운데가 밝은 1px 선. `--lit`은 화면에 하나 |
| 윗띠 | `.oml-topband`(+ `data-surface="applicant"`) `.oml-wordmark` `.oml-star` | 채용 담당자 웹 맨 위의 어두운 띠. 같은 제품임을 알리는 자리 |
| 둘 중 하나 | `.oml-seg` > `button[aria-pressed]` | |
| 신뢰도 배지 | `.oml-badge[data-grade="A"\|"B"\|"C"]` > `b.oml-badge__letter` + `span.oml-badge__text`, `.oml-badge--sm` | A 채운 칩·꽉 찬 원 / B 실선 테두리·반 찬 원 / C 점선 테두리·빈 원. `--sm`은 글자를 숨기므로 `role="img"`와 `aria-label`을 단다 |
| 평가 축 | `.oml-axis[data-axis="direct"\|"verify"\|"correct"\|"learn"]` | 지시하기 ▸ / 검증하기 ✓ / 바로잡기 ↺ / 이해하고 배우기 ◇. 기호는 CSS로 그린다 |
| 가림 | `.oml-redacted[role="img"][aria-label="가려진 내용"]` > `span.oml-redacted__label` "가림" | 빗금 띠. 너비는 `style="--w:6em"` |
| 근거 판정 | `.oml-judge[data-state="pass"\|"fail"][style="--v:.82"]` > `__label` `__track`(`__fill`, `__tick` > "0.70") `__value` `__state` | 통과는 꽉 찬 띠와 채운 점 "근거 충분", 미달은 빗금 띠와 빈 점 "근거 부족". `--compact`는 이름표를 숨긴다 |
| 표 한 줄 | `.oml-table` > `.oml-row` > `__source`(`__name` `__role`) `__big` `__sub` + 배지 | 900px 아래에서 세로로 쌓인다 |
| 대화 | `.oml-chat` > `.oml-bubble[data-from="me"\|"agent"]` > `__who` | |
| 근거 장면 | `.oml-scene` > `__head`(`__source` `__meta` 배지) `ol.oml-scene__turns` > `li.oml-turn[data-from]`(`__who` `__text`) `__foot`(근거 판정 + `__axes`) | |

### 핵심 순간 1: 이력서 줄에 디테일이 붙는다

이력서는 어두운 화면 위의 밝은 종이(`.oml-sheet`)다. 제안은 종이 밖 어두운 쪽에 뜬 카드이고, 가는 선으로 제 줄에 이어진다. 종류는 둘이다: 있는 줄에 구절을 더하는 `data-kind="detail"`, 줄 사이에 새 줄을 끼우는 `data-kind="insert"`.

```html
<div class="oml-review"><div class="oml-review__inner">
  <div class="oml-review__bar">
    <div class="oml-seg" role="group">
      <button data-view="diff" aria-pressed="true">변화 보기</button>
      <button data-view="final" aria-pressed="false">최종 본문만</button>
    </div>
  </div>
  <article class="oml-sheet" data-view="diff">
    <ul class="oml-sheet__list">
      <li class="oml-line" data-kind="detail" data-state="proposed">
        <span class="oml-line__text">원래 문장<ins class="oml-add">, <span data-text>더해질 구절</span></ins></span>
        <span class="oml-motes" aria-hidden="true"><i></i><i></i><i></i></span>
        <aside class="oml-suggest-card" aria-label="수정 제안">
          <div class="oml-suggest-card__head"><span class="oml-eyebrow">세부 내용 더하기</span><span class="oml-axis" data-axis="verify">검증하기</span></div>
          <p class="oml-suggest-card__text">더해질 구절</p>
          <div class="oml-suggest-card__ev"><span>코딩 에이전트 세션 · <span class="oml-mono">2026-07-03 · #0412</span></span>
            <span class="oml-badge oml-badge--sm" data-grade="B" role="img" aria-label="B 제3자 기록 · 검증 어려움"><b class="oml-badge__letter">B</b></span></div>
          <div class="oml-judge oml-judge--compact" data-state="pass" style="--v:.82">…</div>
          <div class="oml-suggest-card__actions">
            <button class="oml-btn oml-btn--primary oml-btn--sm">받기</button>
            <button class="oml-btn oml-btn--ghost oml-btn--sm">고치기</button>
            <button class="oml-btn oml-btn--quiet oml-btn--sm">넘기기</button>
          </div>
        </aside>
      </li>
    </ul>
  </article>
</div></div>
```

새 줄 끼우기는 같은 `li`에 `data-kind="insert"`를 주고 문장 전체를 `<ins class="oml-add">` 안에 둔다.

JS가 할 일은 속성 바꾸기뿐이다. 움직임은 CSS가 한다.

| 순간 | JS | 보이는 것 |
| --- | --- | --- |
| 제안이 뜬다 | 없음(`data-state="proposed"`로 그리면 된다) | 먼지 세 알이 짧은 곡선으로 날아와 줄 왼쪽에 내려앉고, 카드와 더해질 글자가 떠오른다 |
| 받기 | 줄에 `.is-landing`을 붙이고 900ms 뒤(움직임 줄이기면 200ms) 떼면서 `data-state="accepted"` | 먼지가 글자 속으로 감겨 들고, 더해진 구절 위로 가는 빛이 한 번 지나가고, 푸른 글자가 본문 색으로 가라앉고, 카드가 줄 쪽으로 접힌다. 로딩에서 먼지가 별에 붙는 것과 같은 움직임이다 |
| 넘기기 | `.is-skipping` → 360ms 뒤 `data-state="skipped"` | 더해질 글자와 카드가 흐려지며 사라진다 |
| 변화 보기 / 최종 본문만 | `.oml-sheet`의 `data-view`를 `diff` / `final`로, 두 단추의 `aria-pressed` | `diff`는 받은 구절에 옅은 밑줄이 남고, `final`은 표시 없이 본문만(받지 않은 제안은 숨는다) |

`.oml-review`가 1080px 이상이면 카드가 종이 오른쪽 레일에 서고, 좁으면 제 줄 바로 아래에 놓인다. 레일에서 제안 둘이 220px보다 가까우면 카드가 겹친다(서로 밀어내지 않는다). 한 번에 한 제안만 펼치거나 간격을 띄운다.

### 핵심 순간 2: 답 아래 출처가 펼쳐진다

```html
<div class="oml-qa">
  <p class="oml-question">질문</p>
  <div class="oml-answer"><p>답</p></div>
  <details class="oml-sources">
    <summary>
      <span><span class="oml-sources__when-closed">출처 <span class="oml-sources__count">3</span>개 펼치기</span>
            <span class="oml-sources__when-open">출처 <span class="oml-sources__count">3</span>개 접기</span></span>
      <span class="oml-sources__grades"><!-- .oml-badge--sm × n --></span>
      <span class="oml-sources__chev" aria-hidden="true"></span>
    </summary>
    <div class="oml-sources__rule" aria-hidden="true"></div>
    <div class="oml-sources__list"><article class="oml-scene">…</article></div>
  </details>
</div>
```

JS 없이 `<details>`의 `[open]`만으로 움직인다. 가는 선 하나가 왼쪽에서 오른쪽으로 그어지고(로딩에서 출처 칸 위에 줄이 그어지는 것과 같은 몸짓), 근거 장면 카드가 70ms 간격으로 6px 올라오며 나타난다. 닫힌 상태에서는 개수 옆에 배지 글자(A/B/C)가 보인다. 다시 열 때도 움직임을 되풀이하려면 `toggle` 이벤트에서 `animation`을 한 번 비웠다 되돌린다(`demo.html`에 있다).

## 기존 화면에 입히기

`theme.css`의 3절(compat)이 지금 화면의 클래스 이름(`.btn`, `.card`, `.pill`, `.row`, `.inp`, `.chip`, `.badge`, `.bub`, `.tab` …)과 JS가 박는 인라인 색을 그대로 받아 새 무드로 바꾼다. 화면마다 바꿀 것은 세 가지다. 줄 번호 대신 따옴표 안 문자열로 찾는다.

| 화면 | `<html>` 속성 | 글꼴 줄 | `theme.css` 링크 |
| --- | --- | --- | --- |
| `web/applicant_welcome.html` | `data-surface="applicant"` | Noto Sans KR 줄을 위 "글꼴"의 줄로 교체 | 이미 있음. 인라인 `</style>` **뒤**에 있어야 한다 |
| `web/applicant_main.html` | `data-surface="applicant"` | 교체 | 이미 있음 |
| `web/applicant_resume.html` | `data-surface="applicant"` | 글꼴 줄이 없다. `<title>` 다음에 추가 | 이미 있음 |
| `web/recruiter.html` | `data-surface="recruiter"` | 교체 | 이미 있음 |

`data-surface`가 없으면 compat 규칙(`[data-surface] …`)이 하나도 걸리지 않는다. 속성을 꼭 단다.

### 오프닝을 붙이는 자리

- `applicant_welcome.html`은 이미 `#stage`에 `mount(st, {mode: 'first-run'})`로 붙어 있다. 720×560 무대에서 글자 칸 네 개가 한 줄에 들어가는 것을 확인했다. 더하면 좋은 것 두 가지:
  - 응답의 `r.role`, `r.label`을 `resolveSource(id, {big, sub, role: r.role, label: r.label})`로 넘기면 칸의 역할·이름이 응답 값으로 바뀐다.
  - 다 찾은 뒤 `c.setAction({label: '기록 고르러 가기', onClick: finish})`를 부르면 장면 안에 주 단추가 뜬다(좁은 무대에서는 오른쪽 위, 넓으면 아래 가운데).
- `finish()`는 마지막 `resolveSource` 뒤 길어도 5.3초 안에 풀린다(먼지가 닿기를 3.4초까지 기다리고, 가장 밝은 순간이 1.9초).
- 평소 실행: `applicant_main.html`의 `<body>` 맨 끝에
  ```html
  <script src="/brand/cosmos.js"></script>
  <script>
    if (window.OneMoreLineCosmos && !sessionStorage.omlOpened) {
      sessionStorage.omlOpened = '1';
      const c = OneMoreLineCosmos.mount(document.body, {mode: 'open'});
      c.finish().then(() => c.destroy());
    }
  </script>
  ```
  창을 처음 열 때 한 번만 돈다(화면 사이를 오갈 때는 돌지 않는다).

### CSS로는 못 고치는 것 (고치면 더 단단해진다)

| 파일 | 무엇 | 지금 | 제안 |
| --- | --- | --- | --- |
| `applicant_main.html`, `recruiter.html` | 가림 span의 인라인 `style="background:#15181E;color:#15181E;…"` | compat이 그 문자열을 그대로 찾아 빗금+"가림"으로 덮는다. 문자열이 한 글자라도 바뀌면 검은 띠로 돌아간다 | `class="redact"`로 바꾸고 인라인 style 제거 (`applicant_resume.html`과 같은 클래스) |
| `applicant_main.html`의 `BADGE`/`pill()`, `recruiter.html`의 `badgePill()` | 등급 알약의 인라인 색 | 위치와 바탕 hex로 등급을 짐작해 A 채움 / B 실선 / C 점선을 입힌다 | `class="badge A"` / `"badge B"` / `"badge C"`를 주고 인라인 색 제거 |
| `applicant_welcome.html` | 등급 알약이 역할 알약과 같은 `p-green/p-orange/p-gray` | 둘째 알약(`.pill + .pill`)을 등급으로 본다 | 등급 알약에 `data-grade="A|B|C"` 추가 |
| `applicant_resume.html`의 `.score` (`근거 판정 0.86`) | 0.70을 넘었는지 알 수 있는 표시가 없다 | 숫자만 보인다 | `class="score pass"` / `"score below"` 또는 `data-pass="1|0"`. 그러면 통과는 실선, 미달은 점선에 "기준 0.70 미만"이 붙는다 |
| `recruiter.html`의 답·출처·오류 카드 | 인라인 style 앞부분으로 찾는다 | style 문자열 순서가 바뀌면 면 구분이 사라진다 | `class="answer"`, `class="src"`, `class="err-card"` |
| `applicant_main.html`의 바깥 틀·왼쪽 메뉴·진행 막대·요약 카드 | 인라인 색 | hex → 토큰 매핑(`[style*="#hex"]` + `!important`)으로 덮는다 | 클래스로 옮기면 매핑이 필요 없어진다 |

인라인 색이 있는 요소에 JS로 `el.style.x = …`를 쓰면 브라우저가 style 문자열을 `rgb(…)`로 다시 써서 매핑이 풀린다. 그런 요소는 클래스로 바꾼다. compat은 `color-mix()`를 쓴다(Safari 16.2+, Chrome 111+).

이력서 종이(`.doc`) 안에서는 `--oml-*` 토큰이 종이 값으로 다시 정의된다. 그래서 `oml-*` 부품을 종이 안에 넣으면 저절로 종이 위 색을 쓴다.

## README용 오프닝 (`docs/hero.*`)

GitHub README는 스크립트를 돌리지 않으므로 `cosmos.js`를 그대로 녹화해 둔다. `scripts/export_hero.mjs`가 헤드리스 Chromium에서 `manual: true`로 띄우고 1/60초씩 넘기며 찍는다. 시드와 걸음이 고정이라 다시 돌려도 같은 프레임이 나온다.

| 파일 | 내용 |
| --- | --- |
| `docs/hero.gif` | 1200×675, 7초, 20fps, 끝이 처음으로 녹아드는 반복. README의 `<img>`용 |
| `docs/hero.webp` | 같은 반복, 30fps. GIF보다 작고 곱다 |
| `docs/hero.png` | 1600×900, 별이 가장 밝게 머무는 순간 |

```sh
PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core node scripts/export_hero.mjs
```

`cosmos.js`의 그림을 바꾸면 다시 뽑는다. node, ffmpeg, img2webp가 필요하고, 자세한 것은 스크립트 머리 주석에 있다.

## 주의할 점

- **빛은 하나만.** `--oml-glow-2`는 한 화면에 한 곳에만 쓴다. 카드마다 빛을 두르면 별이 묻힌다.
- **색만으로 구분하지 않는다.** 신뢰도 배지는 글자(A/B/C)·테두리 모양(채움/실선/점선)·기호가 함께 다르다. 근거 판정은 숫자와 "근거 충분/근거 부족" 글자가 함께 나온다.
- **고정된 말.** 배지 "A 제3자 기록 · 검증 가능 / B 제3자 기록 · 검증 어려움 / C 자기 기록", 평가 축 "지시하기 · 검증하기 · 바로잡기 · 이해하고 배우기", 근거 판정 기준선 0.70은 바꾸지 않는다.
- **이력서 종이 위에서는 종이 토큰을 쓴다.** `--oml-text-*`는 어두운 면용이라 종이 위에서는 읽히지 않는다.
- **채용 담당자 웹의 CSP.** `app/recruiter.py`의 CSP(`style-src 'self' 'unsafe-inline' fonts.googleapis.com`, `img-src 'self' data:`)로 `theme.css`와 `cosmos.js`가 그대로 돈다. `cosmos.js`는 `<style>` 하나를 끼워 넣고 필름 입자를 `data:` 그림으로 쓴다. `app/brand.py`가 `/brand/<이름>`으로 css·js·svg·png만 내보내므로 `demo.html`과 이 문서는 밖으로 나가지 않는다.
- **아이콘·영상에 생성 이미지를 쓰지 않는다.** 아이콘은 SVG 코드, README의 `docs/hero.*`는 `cosmos.js`를 그대로 녹화한 것이다(`scripts/export_hero.mjs`).
