const $app = document.getElementById("app");
const $toast = document.getElementById("toast");
const STYLE_NAMES = { film: "필름", neon: "네온", poster: "포스터" };
let status = { genres: [], artists: [], ai: {} };

/* ── 도구 ── */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k in el && k !== "list" && k !== "form") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(Infinity).filter((x) => x != null && x !== false));
  return el;
}
async function api(path, method = "GET", body) {
  let r;
  try {
    r = await fetch("/api" + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new Error("앱과 연결이 끊겼어요. 앱이 켜져 있는지 확인해 주세요.");
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "입력한 내용을 다시 확인해 주세요.");
  return data;
}
let toastTimer;
function toast(text, action, run) {
  $toast.replaceChildren(text, action ? h("button", { onclick: () => { $toast.classList.remove("on"); run(); } }, action) : "");
  $toast.classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $toast.classList.remove("on"), action ? 7000 : 4000);
}
const fail = (e) => toast(e.message);
const day = (d) => {
  if (!d) return "";
  const [y, m, n] = d.split("-").map(Number);
  return `${y}년 ${m}월 ${n}일(${"일월화수목금토"[new Date(y, m - 1, n).getDay()]})`;
};
const shortDay = (d) => (d || "").replaceAll("-", ".");
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const show = (...nodes) => { document.querySelectorAll("video").forEach((v) => v.pause()); $app.replaceChildren(...nodes); window.scrollTo(0, 0); };

/* ── 티켓 ── */
/* 티켓마다 다른 줄무늬. 그림일 뿐 읽히는 바코드는 아니다 */
function bars(seed) {
  let n = [...seed].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7), x = 0;
  const stops = [];
  while (x < 100) {
    n = (n * 1103515245 + 12345) >>> 0;
    const ink = 0.5 + ((n >>> 16) % 4) * 0.45, gap = 0.6 + ((n >>> 20) % 3) * 0.5, end = Math.min(100, x + ink);
    stops.push(`currentColor ${x}% ${end}%`, `#0000 ${end}% ${Math.min(100, end + gap)}%`);
    x = end + gap;
  }
  return h("div", { class: "bars", "aria-hidden": "true", style: `background:linear-gradient(90deg,${stops.join(",")})` });
}
/* 배경 그림 위에 오린 가수를 올린다. 오린 그림이 없으면 장면 사진을 배경에 스며들게 한다 */
function poster(s) {
  if (!s.cut) return h("div", { class: "who soft" }, h("img", { src: s.image, alt: "", style: `object-position:${s.focus[0] * 100}% ${s.focus[1] * 100}%` }));
  const who = h("div", { class: s.close ? "who close" : "who" });
  who.append(h("img", { alt: "", onload: (e) => who.style.setProperty("--a", e.target.naturalWidth / e.target.naturalHeight), src: s.cut }));
  return who;
}
function ticket(t, { play = false } = {}) {
  const front = t.scenes[t.front];
  const [year, month, date] = (t.date || "").split("-");
  const no = t.no ? "No. " + String(t.no).padStart(4, "0") : "새 티켓";
  const stub = () => h("div", { class: "stub" }, h("div", { class: "top-line" }, "명장면 티켓"),
    h("div", {}, h("div", { class: "big-date" }, date ? `${+month}.${+date}` : t.no || "1"), h("div", { class: "year" }, date ? year : "번째 순간")),
    h("div", {}, bars(t.id || "new"), h("div", { class: "no" }, no)));
  const frontFace = h("div", { class: "face front" },
    h("div", { class: "art" }, poster(front),
      h("div", { class: "print" }, h("div", { class: t.title.length > 11 ? "name long" : "name" }, t.title), h("div", { class: "info" }, [t.artist, t.venue].filter(Boolean).join(", "))),
      play ? h("span", { class: "play-mark" }, "이 순간 보기") : null),
    stub(), play ? h("button", { class: "open", type: "button", "aria-label": "이 순간의 원본 영상 재생하기", onclick: () => watchMoment(t) }) : null);
  const back = h("div", { class: "face back", inert: true }, stub(), h("div", { class: "memo" },
    h("p", { class: "cap" }, "그날의 기록"), h("p", { class: "line" }, t.back_text || "아직 남긴 기록이 없어요"),
    t.question && t.back_text ? h("p", { class: "q" }, t.question) : null));
  const el = h("article", { class: `ticket ${t.style}`, ...(play ? {} : { role: "img", "aria-label": `${t.title} 티켓` }) }, h("div", { class: "leaf" }, frontFace, back));
  el.flip = (on = !el.classList.contains("flipped")) => {
    el.classList.toggle("flipped", on);
    back.inert = !on; frontFace.inert = on;
    return on;
  };
  return el;
}

/* 티켓을 누르면 원본 영상이 원래 비율 그대로 열린다. 앞면 장면부터, 이어서 나머지를 가수 → 후렴 → 함성 순서로 재생한다. */
function watchMoment(t) {
  const front = t.scenes[t.front], list = [front, ...t.scenes.filter((s) => s !== front)];
  let n = 0;
  const pips = h("div", { class: "pips" }, list.map(() => h("i"))), label = h("div", { class: "now-label" });
  const video = h("video", { playsInline: true, preload: "auto", onclick: () => (video.paused ? video.play().catch(() => {}) : video.pause()) });
  const sound = h("button", { type: "button", onclick: () => { video.muted = !video.muted; sound.textContent = video.muted ? "소리 켜기" : "소리 끄기"; } }, "소리 끄기");
  const shut = () => { if (box.open) box.close(); video.onended = null; video.pause(); video.removeAttribute("src"); video.load(); box.remove(); };
  const box = h("dialog", { class: "player", "aria-label": `${t.title} 원본 영상`, onclick: (e) => e.target === box && shut(), onclose: () => box.isConnected && shut() },
    video, pips, h("div", { class: "tools" }, t.demo ? null : sound, h("button", { type: "button", onclick: shut }, "닫기")), label);
  const load = (i) => {
    n = i;
    video.src = list[i].clip; label.textContent = list[i].label;
    [...pips.children].forEach((p, k) => p.style.setProperty("--p", k < i ? 1 : 0));
    video.play().catch((e) => { if (e.name !== "AbortError" && box.open) { shut(); toast("영상을 재생하지 못했어요"); } });
  };
  video.ontimeupdate = () => video.duration && pips.children[n].style.setProperty("--p", video.currentTime / video.duration);
  video.onended = () => (n + 1 < list.length ? load(n + 1) : shut());
  document.body.append(box);
  box.showModal();
  load(0);
}
/* 가수를 다 오릴 때까지 기다렸다가 그림을 바꾼다 */
const cuttingNote = () => h("p", { class: "working cutting", role: "status" }, "가수를 오려서 포스터를 만들고 있어요. 기다리지 않아도 돼요.");
async function untilCut(look, alive) {
  for (;;) {
    await new Promise((r) => setTimeout(r, status.public ? 3000 : 1500));
    if (!alive()) return null;
    let now;
    try { now = await look(); } catch { return null; }
    if (!alive()) return null;
    if (!now.cutting) return now;
  }
}

/* ── 티켓 묶음 ── */
/* 초대받아 간 공연의 티켓은 초대한 티켓 바로 아래에 잇는다. 이야기 묶음은 가장 최근 티켓이 있는 것부터 */
function stories(tickets) {
  const all = new Map(tickets.map((t) => [t.id, t])), done = new Set(), groups = [];
  const next = (t) => tickets.filter((x) => x.from === t.id).reverse();
  const walk = (t, group) => { done.add(t.id); group.push(t); next(t).forEach((x) => walk(x, group)); return group; };
  for (let t of tickets) {
    if (done.has(t.id)) continue;
    while (all.has(t.from)) t = all.get(t.from);
    groups.push(walk(t, []));
  }
  return groups;
}
const card = (t) => h("a", { href: "#/t/" + t.id, "aria-label": `${t.title} 티켓 보기` }, ticket(t));
/* 티켓 사이에는 초대한 티켓의 기록을, 맨 끝에는 마지막 티켓의 기록을 적어 한 이야기로 읽히게 한다 */
const story = (group) => h("div", { class: "story" }, group.map((t, i) => {
  if (!i) return card(t);
  const from = group.find((x) => x.id === t.from);
  return [h("p", { class: "thread" }, h("b", {}, from.back_text || from.title), h("span", {}, "이 순간이 데려온 공연")), card(t)];
}), group.length > 1 && group.at(-1).back_text ? h("p", { class: "thread last" }, h("b", {}, group.at(-1).back_text)) : null);

/* ── 소개 (첫 화면) ── */
/* 견본 티켓. 공연, 가수, 장면 모두 직접 그리고 지어낸 것이다 */
const demo = (style = "film") => ({ id: "demo", no: 1, demo: true, title: "광안리 밤바다 라이브", artist: "파도우체국", venue: "광안리해수욕장", date: "2026-12-20", style, front: 0,
  question: "노래하는 모습을 가까이 크게 담으셨네요. 이 순간을 찍고 싶었던 이유가 있나요?", back_text: "친구랑 바닷바람 맞으며 마지막 곡까지 같이 부른 날",
  scenes: ["가수가 크게 나온 순간", "되풀이되는 부분", "소리가 갑자기 커진 순간"].map((label, i) => ({ label, clip: `demo/clip${i}.mp4`, image: "demo/scene.jpg", cut: "demo/singer.webp", focus: [0.51, 0.5] })) });
const goNew = (text = "티켓 만들기") => h("a", { class: "btn main", href: "#/new" }, text);

async function home() {
  const mine = await api("/tickets");
  const pile = h("div", { class: "pile" }, h("div", { "aria-hidden": "true" }, ticket(demo("poster"))), h("div", { "aria-hidden": "true" }, ticket(demo("neon"))), h("div", {}, ticket(demo(), { play: true })));
  /* 스타일을 누르면 견본 티켓이 바로 바뀐다 */
  const tryBox = h("div", { class: "try-ticket" }, ticket(demo("neon")));
  const styles = h("div", { class: "chips", role: "radiogroup", "aria-label": "견본 티켓 스타일" }, Object.entries(STYLE_NAMES).map(([k, n]) => h("label", { class: "chip" },
    h("input", { type: "radio", name: "demo", checked: k === "neon", onchange: () => tryBox.replaceChildren(ticket(demo(k))) }), h("span", {}, n))));
  const back = ticket(demo());
  back.flip(true);
  const ask = (q, ...a) => h("details", {}, h("summary", {}, q), h("p", {}, a));
  show(h("div", { class: "intro" },
    h("section", { class: "hero" },
      h("div", { class: "say" }, h("h1", {}, "지난 공연의 한 장면이,", h("br"), "다음 부산 공연의", h("br"), "초대장이 돼요"),
        h("p", { class: "lead" }, "공연에서 찍은 영상을 올리면 명장면을 찾아 티켓으로 만들어요. 그 티켓을 보고 AI가 어울리는 부산 공연에 초대해요."),
        h("div", { class: "row" }, goNew(mine.length ? "티켓 만들기" : "첫 티켓 만들기"), mine.length ? h("a", { class: "btn line", href: "#/my" }, `내 티켓 ${mine.length}장 보기`) : h("button", { class: "btn line", onclick: () => document.getElementById("can").scrollIntoView({ behavior: "smooth" }) }, "무엇을 할 수 있나요?")),
        h("p", { class: "small-text mute" }, "회원가입 없이 무료로 써 볼 수 있어요.")),
      h("figure", {}, pile, h("figcaption", { class: "small-text mute" }, "티켓을 눌러 보세요. 공연과 가수는 직접 그린 견본이에요."))),

    h("section", { class: "can", id: "can" }, h("div", { class: "words-side" }, h("h2", {}, "영상 속 명장면이 티켓 앞면이 돼요"),
      h("p", {}, "가수가 크게 나온 순간, 소리가 확 커진 순간, 큰 후렴을 찾아 드려요. 마음에 드는 장면을 고르고 느낌을 바꿔 보세요."), styles, h("a", { class: "more", href: "#/new" }, "내 영상으로 만들기")), tryBox),

    h("section", { class: "can talk" }, h("div", { class: "chat" }, h("div", { class: "q" }, h("img", { src: "demo/scene.jpg", alt: "" }), h("p", {}, demo().question)),
      h("p", { class: "a" }, "친구랑 바닷바람 맞으면서 마지막 곡까지 같이 불렀어"), back),
      h("div", { class: "words-side" }, h("h2", {}, "AI가 그날을 물어보고, 답은 뒷면에 남아요"), h("p", {}, "고른 장면을 보고 질문을 하나 건네요. 편하게 답하면 짧은 기록으로 다듬어 티켓 뒷면에 적어 둬요. 문장은 직접 고칠 수 있어요."),
        h("a", { class: "more", href: "#/my" }, "내 티켓 모아 보기"))),

    h("section", { class: "band" }, h("div", { class: "words-side" }, h("h2", {}, "그 티켓이 다음 부산 공연으로 데려가요"),
      h("p", {}, "좋아하는 가수의 공연이 있으면 가장 먼저, 없으면 비슷한 음악과 순간이 있는 공연을 찾아요. 어울리는 공연이 없으면 억지로 권하지 않아요."),
      h("div", { class: "row" }, h("a", { class: "btn light", href: "#/invite" }, "내 초대장 보기"), h("a", { class: "more", href: "#/prefs" }, "보고 싶은 가수 고르기"))),
      h("div", { class: "sample-invite" }, h("p", { class: "small-text" }, "이 순간 기억나세요?"), ticket(demo()), h("p", { class: "why" }, "친구랑 마지막 곡까지 함께 부른 파도우체국, 부산 떼창 라이브에서 다시 만나요"),
        h("p", { class: "small-text" }, h("span", { class: "tag" }, "예시"), " 겨울 바다 떼창 라이브, 서면 소공연장"))),

    h("section", { class: "faq" }, h("h2", {}, "쓰기 전에 궁금한 것"), h("div", {},
      ask("어떤 영상을 올리면 되나요?", `촬영이 허용된 공연에서 직접 찍은 영상이면 돼요. 노래 한 곡이면 충분하고, ${status.max_seconds / 60}분, ${status.max_bytes / 1024 ** 3}GB까지 올릴 수 있어요.`),
      ask("올린 영상은 어떻게 되나요?", status.public ? `이 앱을 운영하는 팀의 서버로 올라가요. 티켓을 만들면 원본은 지우고, 티켓과 장면은 ${status.keep_days}일 뒤에 지워요.` : "이 컴퓨터에만 저장돼요."),
      ask("다른 사람이 내 티켓을 볼 수 있나요?", status.public ? "아니요. 티켓을 만든 브라우저에서만 보여요. 그래서 다른 휴대폰에서 열거나 브라우저 기록을 지우면 내 티켓을 다시 볼 수 없어요." : "아니요. 이 컴퓨터에서 연 앱에서만 보여요."),
      ask("AI에는 무엇을 보내나요?", "고른 장면 사진 한 장, 직접 적은 글, 후렴을 찾으려고 받아 적은 가사만 보내요. 영상과 소리는 보내지 않아요."),
      ask("추천하는 공연은 진짜인가요?", "공연예술통합전산망(KOPIS)에서 확인한 부산 공연이에요. 견본으로 넣은 가상 공연에는 '예시'라고 적혀 있어요. 날짜와 가격은 예매처에서 한 번 더 확인해 주세요."))),

    h("section", { class: "last" }, h("h2", {}, "휴대폰에 잠들어 있는 공연 영상이 있나요?"), goNew())));
}

/* ── 내 티켓 ── */
async function myTickets() {
  const tickets = await api("/tickets");
  if (!tickets.length) return show(h("section", { class: "empty" }, h("h1", {}, "아직 만든 티켓이 없어요"),
    h("div", { class: "blank" }, "영상 속 한 장면이 여기 들어가요"), h("p", { class: "mute" }, "공연 영상 하나면 첫 티켓을 만들 수 있어요."), goNew("첫 티켓 만들기")));
  const news = h("div", { class: "news" });
  show(h("section", { class: "mine" }, h("h1", {}, "내가 남긴 순간들"), news, h("div", { class: "shelf" }, stories(tickets).map(story))));
  try {
    const d = await api("/invite"), been = d.going.find((c) => c.been);
    if (been) news.append(h("a", { href: "#/invite" }, h("b", {}, "잘 다녀오셨나요?"), h("span", {}, been.name)));
    else if (d.invite) news.append(h("a", { href: "#/invite" }, h("b", {}, "초대장이 와 있어요"), h("span", {}, d.invite.concert.name)));
  } catch { /* 초대장을 못 불러와도 티켓은 보여 준다 */ }
}

/* ── 초대장 ── */
async function invites() {
  const [tickets, prefs] = await Promise.all([api("/tickets"), api("/prefs")]);
  const side = h("div", { class: "side" });
  show(h("section", { class: "inbox" }, h("h1", {}, "부산 공연 초대장"), side));
  if (!prefs.set && !tickets.length) {
    side.append(h("div", { class: "note-box" }, h("h2", {}, "무엇을 좋아하는지 먼저 알려 주세요"), h("p", { class: "mute" }, "티켓을 만들거나 보고 싶은 가수를 고르면, 어울리는 부산 공연을 찾아 초대할게요."),
      h("div", { class: "row" }, goNew(), h("a", { class: "btn line", href: "#/prefs" }, "가수 고르기"))));
    return;
  }
  side.append(h("p", { class: "working" }, "어울리는 부산 공연을 찾고 있어요"));
  try { drawInvite(side, await api("/invite")); } catch (e) { side.replaceChildren(h("p", { class: "error" }, e.message)); }
}

function price(c) {
  if (c.price == null) return "가격 정보 없음";
  return c.price === 0 ? "무료" : c.price.toLocaleString() + "원" + (c.price_from ? "부터" : "");
}
function said(w) {
  const out = { target: "_blank", rel: "noopener noreferrer" };
  const from = [w.source, w.date ? day(w.date) : null].filter(Boolean).join(", ");
  return h("figure", { class: "said" },
    h("figcaption", {}, w.title, w.example ? h("span", { class: "tag" }, "예시(지어낸 말)") : null),
    h("blockquote", {}, "“" + w.text + "”"),
    w.place ? h("p", { class: "spot" }, h("b", {}, w.place), h("a", { href: "https://map.kakao.com/link/search/" + encodeURIComponent("부산 " + w.place), ...out }, "지도에서 보기")) : null,
    w.example ? null : h("p", { class: "small-text mute" }, "출처: ", w.link ? h("a", { href: w.link, ...out }, from) : from));
}
function drawInvite(side, data) {
  side.replaceChildren();
  const i = data.invite, been = data.going.filter((c) => c.been), soon = data.going.filter((c) => !c.been);
  const undo = (c) => async () => { try { drawInvite(side, await api("/invite/" + c.id, "DELETE")); } catch (e) { fail(e); } };
  const when = (c) => [day(c.date), c.venue].filter(Boolean).join(", ") + (c.example ? " (가상)" : "");
  been.forEach((c) => side.append(h("section", { class: "note-box been" }, h("h2", {}, "잘 다녀오셨나요?"),
    h("p", {}, h("b", {}, c.name), h("br"), h("span", { class: "small-text mute" }, when(c))),
    h("div", { class: "row" }, h("a", { class: "btn main small", href: "#/new/" + c.id }, "이 공연 티켓 만들기"), h("button", { class: "text-btn", "aria-label": c.name + "에 안 갔어요", onclick: undo(c) }, "안 갔어요")))));
  if (!data.on) side.append(h("div", { class: "note-box" }, h("h2", {}, "초대장을 꺼 두었어요"), h("p", { class: "mute" }, "티켓 기록만 쓰는 중이에요."), h("a", { class: "btn line small", href: "#/prefs" }, "다시 받기")));
  else if (!i) side.append(h("div", { class: "note-box" }, h("h2", {}, "지금은 알려 드릴 공연이 없어요"), h("p", { class: "mute" }, "어울리는 부산 공연이 생기면 여기에서 초대할게요."), h("a", { class: "btn line small", href: "#/prefs" }, "내 취향 고치기")));
  else {
    const c = i.concert;
    const reply = async (go) => {
      card.querySelectorAll("button").forEach((b) => (b.disabled = true));
      try {
        drawInvite(side, await api("/invite/" + c.id, "POST", { go }));
        toast(go ? "가기로 한 공연에 담았어요" : "이 공연은 더 알리지 않을게요", "되돌리기", async () => { try { drawInvite(side, await api("/invite/" + c.id, "DELETE")); } catch (e) { fail(e); } });
      } catch (e) { fail(e); card.querySelectorAll("button").forEach((b) => (b.disabled = false)); }
    };
    const info = [["언제", [day(c.date), c.time].filter(Boolean).join(" ")], ["어디서", c.venue || "장소 정보 없음"], ["누가", c.artists.join(", ") || "출연진 정보 없음"], ["가격", price(c) + (i.over_price ? " (정한 가격보다 비싸요)" : "")]];
    if (c.price !== 0) info.push(["예매", c.opens ? (/^\d{4}-/.test(c.opens) ? day(c.opens) : c.opens) + "부터" : "예매 시작일 정보 없음"]);
    if (c.entry) info.push(["입장", c.entry]);
    const card = h("article", { class: "invite" },
      i.ticket ? h("div", { class: "past" }, h("a", { href: "#/t/" + i.ticket.id, "aria-label": "지난 티켓 보기" }, ticket(i.ticket)),
        h("div", {}, h("p", { class: "small-text" }, "이 순간 기억나세요?"), i.ticket.back_text ? h("blockquote", {}, i.ticket.back_text) : h("p", {}, i.ticket.title))) : null,
      h("div", { class: "body" }, h("p", { class: "why" }, i.reason),
        h("div", {}, h("p", { class: "show-name" }, c.name), c.example ? h("span", { class: "tag" }, "예시(가상) 공연") : null),
        h("dl", {}, info.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
        c.link ? h("a", { href: c.link, target: "_blank", rel: "noopener noreferrer" }, c.link.includes("kopis.or.kr") ? "공연 정보 보기 (KOPIS)" : "예매처 열기") : null,
        i.word ? said(i.word) : null,
        h("div", { class: "row" }, h("button", { class: "btn main", onclick: () => reply(true) }, "갈래요"), h("button", { class: "btn line", onclick: () => reply(false) }, "관심 없어요")),
        c.source && !c.example ? h("p", { class: "small-text mute" }, "출처: " + c.source) : null));
    side.append(card);
  }
  if (soon.length) side.append(h("section", { class: "going" }, h("h2", {}, "가기로 한 공연"), h("ul", {}, soon.map((c) => h("li", {},
    h("span", {}, h("b", {}, c.name), h("br"), h("span", { class: "small-text mute" }, when(c))),
    h("button", { class: "text-btn", "aria-label": c.name + " 취소", onclick: undo(c) }, "취소")))),
    h("p", { class: "small-text mute" }, "다녀오면 여기에서 다음 티켓을 만들 수 있어요.")));
}

/* ── 티켓 만들기 ── */
function lengthOf(file) {
  return new Promise((done) => {
    const v = document.createElement("video"), url = URL.createObjectURL(file);
    const end = (sec) => { clearTimeout(timer); v.removeAttribute("src"); URL.revokeObjectURL(url); done(Number.isFinite(sec) ? sec : 0); };
    const timer = setTimeout(() => end(0), 4000);
    v.preload = "metadata"; v.onloadedmetadata = () => end(v.duration); v.onerror = () => end(0);
    v.src = url;
  });
}
/* 영상을 4MB씩 나눠 순서대로 올린다. 인터넷이 잠깐 끊기면 그 조각만 다시 보낸다 */
async function sendParts(file, progress, here) {
  const { id } = await api("/parts", "POST", { name: file.name, size: file.size, allowed: true }), step = 12 * 1024 ** 2;
  for (let at = 0; at < file.size; ) {
    let r = null;
    for (let n = 1; !r; n++) {
      if (!here()) return null;
      try { r = await fetch(`/api/parts/${id}?at=${at}`, { method: "PUT", body: file.slice(at, at + step) }); if (r.status >= 500) r = null; } catch { /* 다시 보낸다 */ }
      if (!r && n >= 5) throw new Error("영상을 올리지 못했어요. 인터넷 연결을 확인하고 다시 해 주세요.");
      if (!r) await new Promise((ok) => setTimeout(ok, n * 1000));
    }
    const now = await r.json().catch(() => ({}));
    if (!r.ok || !(now.got >= 0)) throw new Error(typeof now.detail === "string" ? now.detail : "영상을 올리지 못했어요. 다시 해 주세요.");
    at = now.got;
    progress(at / file.size);
  }
  return api(`/parts/${id}/done`, "POST");
}
let draft;
const making = () => location.hash.split("/")[1] === "new";
const step = (n, ...kids) => show(h("div", { class: "make" }, h("div", { class: "steps", role: "img", "aria-label": `5단계 중 ${n}단계` }, [1, 2, 3, 4, 5].map((i) => h("i", { class: i <= n ? "on" : "" }))), kids));

async function newTicket(id) {
  let show = null; // 초대받아 다녀온 공연이면 아는 정보를 미리 채운다
  if (id) try { show = await api("/going/" + id); } catch { return location.replace("#/invite"); } // 이미 티켓을 만들었거나 취소한 공연
  if (id && location.hash !== "#/new/" + id) return;
  draft = { history: [], show, info: show ? { title: show.name.slice(0, 60), artist: show.artist.slice(0, 40), venue: (show.venue || "").slice(0, 40), date: show.date, genres: show.genres } : { title: "", artist: "", venue: "", date: "", genres: [] } };
  const input = h("input", { type: "file", accept: "video/*,.mov,.mkv", onchange: () => input.files[0] && choose(input.files[0]) });
  const error = h("p", { class: "error", role: "alert" });
  /* 확인 칸을 누르기 전에 고른 영상은 들고 있다가, 누르면 바로 올린다 */
  let waiting;
  const allowed = h("input", { type: "checkbox", onchange: () => { error.textContent = ""; if (allowed.checked && waiting) send(waiting); } });
  const promise = h("label", { class: "promise" }, allowed, h("span", {}, "촬영이 허용된 공연에서 직접 찍은 영상이에요"));
  const drop = h("label", { class: "drop" }, input, h("h2", {}, "공연 영상 고르기"), h("p", { class: "mute" }, "노래 한 곡이면 충분해요", h("br"), h("span", { class: "small-text" }, `${status.max_seconds / 60}분, ${status.max_bytes / 1024 ** 3}GB까지`)));
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && choose(e.dataTransfer.files[0]); };
  const mine = draft;
  if (status.public) api("/warm", "POST").catch(() => {}); // 영상을 고르고 올리는 동안 무거운 서버를 미리 깨운다
  /* 올리기 전에 길이와 크기부터 본다. 브라우저가 못 여는 형식이면 길이는 서버가 확인한다 */
  async function choose(file) {
    waiting = null;
    error.textContent = "";
    const seconds = await lengthOf(file);
    if (draft !== mine) return;
    const long = seconds > status.max_seconds, big = file.size > status.max_bytes;
    if (long || big) {
      input.value = "";
      error.textContent = long ? `${Math.floor(seconds / 60)}분 ${Math.floor(seconds % 60)}초짜리 영상이에요. ${status.max_seconds / 60}분보다 짧게, 노래 한 곡만 잘라서 올려 주세요.`
        : `${(file.size / 1024 ** 3).toFixed(1)}GB 영상이에요. ${status.max_bytes / 1024 ** 3}GB보다 작게, 노래 한 곡만 잘라서 올려 주세요.`;
      return;
    }
    send(file);
  }
  function send(file) {
    if (!allowed.checked) {
      waiting = file;
      error.textContent = "위의 확인 칸을 누르면 영상을 올릴게요.";
      return allowed.focus();
    }
    waiting = null;
    allowed.disabled = true;
    const bar = h("i"), box = h("div", { class: "drop", style: "cursor:default" }, h("h2", {}, "영상을 올리고 있어요"), h("div", { class: "bar", style: "width:100%" }, bar));
    error.textContent = "";
    drop.replaceWith(box);
    const back = (msg) => { input.value = ""; allowed.disabled = false; box.replaceWith(drop); error.textContent = msg; };
    const here = () => draft === mine && making();
    sendParts(file, (part) => (bar.style.width = part * 100 + "%"), here).then((video) => {
      if (!here()) return;
      draft.video = video; draft.local = URL.createObjectURL(file); watch(mine); infoStep();
    }, (e) => back(e.message));
  }
  step(1, h("h1", {}, show ? "다녀온 공연의 순간을 남겨요" : "어떤 공연의 순간을 남길까요?"),
    show ? h("div", { class: "came" }, show.before ? ticket(show.before) : null, h("p", {}, show.before ? h("span", { class: "small-text mute" }, "이 순간이 데려온 공연") : null, h("b", {}, show.name))) : null, promise, drop, error,
    h("p", { class: "small-text mute" }, (status.public ? `영상은 이 앱을 운영하는 팀의 서버로 올라가요. 티켓을 만들면 원본은 지우고, 티켓에 쓴 장면은 ${status.keep_days}일 뒤에 지워요. 티켓은 이 브라우저에서만 보여요. ` : "영상은 이 컴퓨터에만 저장돼요. ") + "AI가 연결돼 있으면 고른 장면 사진 한 장, 적은 글, 후렴을 찾으려고 받아 적은 가사만 AI로 보내요."));
}

/* 정보를 적는 동안 뒤에서 장면을 찾는다 */
function watch(d) {
  d.ready = (async () => {
    while (d.video.status === "working") {
      await new Promise((r) => setTimeout(r, status.public ? 2000 : 900));
      d.video = await api("/videos/" + d.video.id);
    }
    if (d.video.status === "failed") throw new Error(d.video.error);
    return d.video;
  })();
  d.ready.catch(() => {});
}

function infoStep() {
  const i = draft.info, mine = draft;
  const text = (key, label, hint, extra = {}) => h("label", { class: "field" }, h("span", {}, label, " ", hint ? h("em", {}, hint) : ""), h("input", { type: "text", value: i[key], maxLength: 40, autocomplete: "off", oninput: (e) => (i[key] = e.target.value), ...extra }));
  const work = h("p", { class: "working", role: "status" }, "영상에서 명장면을 찾고 있어요");
  draft.ready.then((v) => { work.classList.add("done"); work.textContent = v.scenes.length ? `장면 ${v.scenes.length}개를 찾았어요` : "영상을 다 봤어요"; }, (e) => { work.className = "error"; work.textContent = e.message; });
  const next = h("button", { class: "btn main" }, "장면 보러 가기");
  step(2, h("h1", {}, "어떤 공연이었나요?"), work, h("form", { style: "display:grid;gap:20px", onsubmit: async (e) => {
    e.preventDefault();
    next.disabled = true; next.textContent = "장면을 찾고 있어요";
    try { await mine.ready; if (draft === mine && making()) sceneStep(); }
    catch (err) { fail(err); next.disabled = false; next.textContent = "장면 보러 가기"; }
  } },
    text("title", "공연 이름", "", { required: true, maxLength: 60, pattern: ".*\\S.*", title: "공연 이름을 적어 주세요" }),
    text("artist", "누구의 무대였나요?", "여러 가수가 나왔다면 이 영상의 가수만", { list: "artists" }),
    h("datalist", { id: "artists" }, status.artists.map((a) => h("option", { value: a }))),
    h("div", { class: "two" }, text("venue", "장소"), h("label", { class: "field" }, h("span", {}, "날짜"), h("input", { type: "date", value: i.date, onchange: (e) => (i.date = e.target.value) }))),
    h("fieldset", { class: "field" }, h("legend", {}, "어떤 음악이었나요? ", h("em", {}, "모르면 비워 두세요")), h("div", { class: "chips", style: "margin-top:8px" }, status.genres.map((g) => h("label", { class: "chip" },
      h("input", { type: "checkbox", checked: i.genres.includes(g), onchange: (e) => (i.genres = e.target.checked ? [...i.genres, g] : i.genres.filter((x) => x !== g)) }), h("span", {}, g))))),
    next));
}

/* 가사를 다 들으면 진짜 후렴인지 확인하고, 아니면 바꾼다. 장면을 고르는 화면에서만 바꾼다 */
async function checkChorus(note) {
  const mine = draft, here = () => draft === mine && note.isConnected;
  while (mine.video.listening) {
    await new Promise((r) => setTimeout(r, status.public ? 3000 : 1500));
    if (!here()) return;
    try { const now = await api("/videos/" + mine.video.id); mine.video.listening = now.listening; } catch { return; }
  }
  while (here() && document.querySelector(".scrub:not([hidden])")) await new Promise((r) => setTimeout(r, 1000)); // 직접 고르는 중에는 화면을 바꾸지 않는다
  if (mine.checked || !here()) return;
  const before = mine.video.scenes, was = before.find((s) => s.kind === "chorus");
  let v;
  try { v = await api(`/videos/${mine.video.id}/chorus`, "POST"); } catch { return; }
  if (!here()) return;
  mine.checked = true;
  const now = v.scenes.find((s) => s.kind === "chorus"), moved = was && now && was.id !== now.id;
  if (moved && mine.front === was.id) mine.front = now.id;
  if (moved) mine.history = [];
  mine.video = v;
  sceneStep();
  if (moved) toast("가사를 들어 보고 후렴을 다시 골랐어요");
}

function sceneStep() {
  const v = draft.video;
  const note = h("p", { class: "working", role: "status" }, "가사를 들으면서 진짜 후렴인지 확인하고 있어요. 기다리지 않아도 돼요.");
  const pickFront = () => { if (!v.scenes.some((s) => s.id === draft.front)) draft.front = v.scenes[0]?.id; };
  pickFront();
  const act = async (btn, run) => { btn.disabled = true; try { await run(); sceneStep(); } catch (e) { fail(e); btn.disabled = false; } };
  let t = v.duration / 2;
  const time = h("output", {}, clock(t));
  const film = h("video", { src: draft.local || v.src, muted: true, playsInline: true, preload: "metadata", onloadedmetadata: () => (film.currentTime = t) });
  const noFilm = h("p", { class: "small-text mute", hidden: true }, "이 브라우저에서는 원본을 미리 볼 수 없어요. 시간만 맞추면 그 장면을 꺼내 드려요.");
  film.onerror = () => { film.hidden = true; noFilm.hidden = false; };
  const scrub = h("div", { class: "scrub", hidden: v.scenes.length > 0 }, film, noFilm,
    h("label", { class: "field" }, h("span", {}, "고른 시간 ", time), h("input", { type: "range", min: 0, max: v.duration, step: 0.1, value: t, oninput: (e) => { t = +e.target.value; time.textContent = clock(t); film.currentTime = t; } })),
    h("button", { class: "btn small", onclick: (e) => act(e.target, async () => {
      draft.history.push(v.scenes);
      draft.video = await api(`/videos/${v.id}/pick`, "POST", { t });
      draft.front = draft.video.scenes.at(-1).id;
    }) }, "이 장면 쓰기"));
  step(3, h("h1", {}, v.scenes.length ? "앞면에 넣을 장면을 골라 주세요" : "마음에 드는 순간을 직접 골라 주세요"),
    v.scenes.length ? h("p", { class: "mute" }, v.scenes.length > 1 ? "고르지 않은 장면도 티켓 안에 남아서 이어서 재생돼요." : "누르면 이 장면이 재생돼요.") : h("p", { class: "mute" }, "뚜렷한 장면을 찾지 못했어요. 막대를 움직여 골라 보세요."),
    v.far ? h("p", { class: "small-text mute" }, "가수 얼굴이 잘 안 보여서, 뒤쪽의 큰 후렴을 앞면으로 추천해요.") : null,
    v.listening ? note : h("span", { hidden: true }),
    h("div", { class: "cands", role: "radiogroup", "aria-label": "앞면 장면" }, v.scenes.map((s) => h("label", { class: "cand" },
      h("input", { type: "radio", name: "front", checked: s.id === draft.front, onchange: () => (draft.front = s.id) }),
      h("img", { src: s.image, alt: "", style: `object-position:${s.focus[0] * 100}% ${s.focus[1] * 100}%` }),
      h("div", {}, h("b", {}, s.reason), h("span", { class: "small-text mute" }, s.label), h("span", { class: "small-text mute" }, `${clock(s.from)}~${clock(s.to)} 재생`))))),
    h("div", { class: "row" },
      v.more ? h("button", { class: "text-btn", onclick: (e) => act(e.target, async () => { draft.history.push(v.scenes); draft.video = await api(`/videos/${v.id}/more`, "POST"); }) }, "다른 후보 받기") : null,
      draft.history.length ? h("button", { class: "text-btn", onclick: () => { draft.video = { ...v, scenes: draft.history.pop() }; sceneStep(); } }, "앞 후보로 돌아가기") : null,
      v.scenes.length ? h("button", { class: "text-btn", "aria-expanded": "false", onclick: (e) => { scrub.hidden = !scrub.hidden; e.target.setAttribute("aria-expanded", String(!scrub.hidden)); } }, "직접 고르기") : null),
    scrub,
    h("div", { class: "row" }, h("button", { class: "btn main", disabled: !v.scenes.length, onclick: () => { draft.style = null; styleStep(); } }, "이 장면으로"), h("button", { class: "text-btn", onclick: infoStep }, "공연 정보 고치기")));
  if (v.listening) checkChorus(note);
}

function sample(extra = {}) {
  const s = draft.video.scenes.find((s) => s.id === draft.front), scenes = [{ ...s, ...draft.cuts?.[s.id] }];
  return { ...draft.info, title: draft.info.title.trim(), style: draft.style, scenes, front: 0, ...extra };
}

function styleStep() {
  const s = draft.video.scenes.find((x) => x.id === draft.front);
  draft.style ??= s.style;
  /* 고르는 동안 질문을 미리 만들어 둔다 */
  const key = JSON.stringify([s.id, draft.info]);
  if (draft.askKey !== key) { draft.askKey = key; draft.asked = api("/question", "POST", { video: draft.video.id, scene: s.id, info: draft.info, show: draft.show?.id }); draft.asked.catch(() => (draft.askKey = null)); }
  const box = h("div", { class: "preview" }, ticket(sample())), note = h("div", {}), mine = draft;
  if (sample().scenes[0].cutting) {
    note.append(cuttingNote());
    untilCut(() => api(`/videos/${mine.video.id}/cut/${s.id}`), () => draft === mine && box.isConnected).then((now) => {
      if (!now) return;
      (mine.cuts ??= {})[s.id] = now; note.replaceChildren(); box.replaceChildren(ticket(sample()));
    });
  }
  step(4, h("h1", {}, "어떤 느낌으로 남길까요?"), box, note,
    h("div", { class: "styles", role: "radiogroup", "aria-label": "티켓 스타일" }, Object.entries(STYLE_NAMES).map(([k, name]) => h("label", { class: "style-opt" },
      h("input", { type: "radio", name: "style", checked: k === draft.style, onchange: () => { draft.style = k; box.replaceChildren(ticket(sample())); } }), name, h("small", {}, k === s.style ? "추천" : "")))),
    h("p", { class: "mute" }, `${STYLE_NAMES[s.style]}을 추천해요. ${s.why}.`),
    h("div", { class: "row" }, h("button", { class: "btn main", onclick: () => askStep() }, "이 느낌으로"), h("button", { class: "text-btn", onclick: sceneStep }, "장면 다시 고르기")));
}

const sourceNote = (src, last) => h("p", { class: "small-text mute" }, src === "ai" ? (last ? "AI가 지난 티켓의 기록과 이 장면을 보고 물었어요." : "AI가 이 장면을 보고 물었어요.") : "AI가 연결되지 않아 기본 질문으로 물었어요.");

async function askStep(followup) {
  const mine = draft, s = draft.video.scenes.find((x) => x.id === draft.front);
  if (!followup) {
    step(5, h("p", { class: "working" }, "이 장면을 보고 물어볼 말을 고르고 있어요"));
    try { mine.q = await mine.asked; } catch (e) { fail(e); return styleStep(); }
    if (draft !== mine || !making()) return;
    mine.answers = [];
  }
  const area = h("textarea", { maxLength: 500, "aria-label": "답 쓰기", placeholder: "떠오르는 대로 적어 주세요" });
  const go = h("button", { class: "btn main" }, "기록하기");
  step(5, h("div", { class: "ask" }, h("img", { src: s.image, alt: "", style: `object-position:${s.focus[0] * 100}% 50%` }), h("div", {}, h("p", {}, followup || mine.q.question), followup ? null : sourceNote(mine.q.source, mine.show?.before?.back_text))),
    h("form", { style: "display:grid;gap:16px", onsubmit: async (e) => {
      e.preventDefault();
      if (!area.value.trim()) return area.focus();
      go.disabled = true; go.textContent = "뒷면에 적고 있어요";
      const answers = [...mine.answers, area.value.trim()];
      try {
        const m = await api("/answer", "POST", { video: mine.video.id, scene: s.id, info: mine.info, show: mine.show?.id, question: mine.q.question, answer: answers.join(" ").slice(0, 500), again: !!followup });
        if (draft !== mine) return;
        mine.answers = answers; mine.memory = m;
        m.followup ? askStep(m.followup) : backStep();
      } catch (err) { fail(err); go.disabled = false; go.textContent = "기록하기"; }
    } }, area, h("div", { class: "row" }, go, h("button", { type: "button", class: "text-btn", onclick: () => { if (!followup) mine.memory = null; backStep(); } }, "건너뛰기"))));
  area.focus();
}

function backStep() {
  const mine = draft, m = draft.memory || { back_text: "", moods: [], emphasis: "unclear" };
  const view = () => { const el = ticket(sample({ back_text: input.value.trim(), question: draft.memory ? draft.q.question : null })); el.flip(true); return el; };
  const input = h("input", { type: "text", maxLength: 60, value: m.back_text, oninput: () => box.replaceChildren(view()) });
  const box = h("div", { class: "preview" });
  box.append(view());
  const go = h("button", { class: "btn main", onclick: async () => {
    go.disabled = true; go.textContent = "티켓을 만들고 있어요";
    try {
      const t = await api("/tickets", "POST", { video: mine.video.id, front: mine.front, scenes: mine.video.scenes.map((s) => s.id), style: mine.style, info: mine.info, show: mine.show?.id,
        question: mine.memory ? mine.q.question : null, answer: mine.memory ? mine.answers.join(" ") : null, back_text: input.value.trim(), moods: m.moods, emphasis: m.emphasis });
      if (draft === mine) { fresh = t.id; location.hash = "#/t/" + t.id; }
    } catch (e) { fail(e); go.disabled = false; go.textContent = "티켓 완성하기"; }
  } }, "티켓 완성하기");
  step(5, h("h1", {}, "뒷면에 이렇게 남길게요"), box, h("label", { class: "field" }, h("span", {}, "그날의 기록 ", h("em", {}, "마음대로 고쳐도 돼요")), input), h("div", { class: "row" }, go));
}

/* ── 티켓 보기 ── */
let fresh;
async function view(id) {
  const all = await api("/tickets");
  let t = all.find((x) => x.id === id);
  if (!t) { show(h("div", { class: "empty" }, h("h1", {}, "티켓을 찾을 수 없어요"), h("a", { class: "btn", href: "#/my" }, "내 티켓으로"))); return; }
  const box = h("div", { class: "big" });
  const flipBtn = h("button", { class: "btn", onclick: () => (flipBtn.textContent = box.firstChild.flip() ? "앞면 보기" : "뒷면 보기") }, "뒷면 보기");
  const draw = (flipped = false) => { const el = ticket(t, { play: true }); box.replaceChildren(el); if (flipped) el.flip(true); flipBtn.textContent = flipped ? "앞면 보기" : "뒷면 보기"; };
  const save = async (change, flipped) => { try { t = await api("/tickets/" + id, "PATCH", change); draw(flipped); watchCut(); return true; } catch (e) { fail(e); } };
  const text = h("input", { type: "text", maxLength: 60, value: t.back_text });
  const thumbs = h("div", { class: "thumbs" }, t.scenes.map((s, i) => h("button", { type: "button", "aria-pressed": String(i === t.front), onclick: async () => {
    if (await save({ front: i })) [...thumbs.children].forEach((b, k) => b.setAttribute("aria-pressed", String(k === i)));
  } }, h("img", { src: s.image, alt: "", style: `object-position:${s.focus[0] * 100}% ${s.focus[1] * 100}%` }), h("span", {}, s.label))));
  const del = h("button", { class: "text-btn", onclick: async () => {
    if (!del.dataset.sure) { del.dataset.sure = 1; del.textContent = "한 번 더 누르면 영상까지 지워지고 되돌릴 수 없어요"; setTimeout(() => { delete del.dataset.sure; del.textContent = "티켓 지우기"; }, 5000); return; }
    try { await api("/tickets/" + id, "DELETE"); location.hash = "#/my"; toast("티켓을 지웠어요"); } catch (e) { fail(e); }
  } }, "티켓 지우기");
  const watchCut = async () => {
    if (!t.scenes.some((s) => s.cutting)) return;
    const note = cuttingNote();
    if (t.scenes[t.front].cutting) box.after(note);
    const now = await untilCut(async () => { const x = (await api("/tickets")).find((k) => k.id === id); return { x, cutting: x.scenes[t.front].cutting }; }, () => box.isConnected);
    note.remove();
    if (!now) return;
    t = { ...t, scenes: now.x.scenes }; draw(box.firstChild.classList.contains("flipped"));
  };
  // 티켓에 적힌 글. 저장하면 앞면과 아래 제목이 함께 바뀐다
  const put = (key, label, extra = {}) => h("label", { class: "field" }, h("span", {}, label), h("input", { type: "text", name: key, value: t[key] || "", maxLength: 40, autocomplete: "off", ...extra }));
  const heading = h("div", {}), head = () => heading.replaceChildren(h("h1", {}, t.title), h("p", { class: "mute" }, [day(t.date), t.venue, t.artist].filter(Boolean).join(", ")));
  const words = h("form", { class: "words", onsubmit: async (e) => {
    e.preventDefault();
    const now = Object.fromEntries(["title", "date", "artist", "venue"].map((k) => [k, words.elements[k].value.trim()]));
    if (await save(now)) { head(); toast("티켓을 고쳤어요"); }
  } }, h("h2", {}, "티켓에 적힌 글"),
    put("title", "제목", { maxLength: 60, required: true, pattern: ".*\\S.*", title: "제목을 적어 주세요" }),
    put("date", "날짜", { type: "date", max: "9999-12-31" }), put("artist", "가수"), put("venue", "장소"),
    h("div", {}, h("button", { class: "btn line small" }, "티켓에 적기")));
  const near = [["이 공연으로 데려온 순간", all.filter((x) => x.id === t.from)], ["이 순간이 데려온 공연", all.filter((x) => x.from === id)]].filter(([, list]) => list.length);
  const linked = near.length ? h("section", { class: "linked" }, near.map(([label, list]) => h("div", {}, h("h2", {}, label), list.map((x) => h("a", { href: "#/t/" + x.id }, ticket(x), h("span", {}, h("b", {}, x.title), x.back_text ? h("span", { class: "small-text mute" }, x.back_text) : null)))))) : null;
  head();
  draw();
  show(h("div", { class: "view" + (fresh === id ? " new" : "") }, box, h("div", { class: "panel" },
    heading,
    h("div", { class: "row" }, flipBtn, h("a", { class: "btn line", href: fresh === id ? "#/invite" : "#/my" }, fresh === id ? "초대장 보러 가기" : "내 티켓으로")),
    linked,
    t.scenes.length > 1 ? h("section", {}, h("h2", { style: "margin-bottom:10px" }, "앞면 장면"), thumbs) : null,
    h("section", {}, h("h2", { style: "margin-bottom:10px" }, "스타일"), h("div", { class: "chips", role: "radiogroup", "aria-label": "스타일" }, Object.entries(STYLE_NAMES).map(([k, n]) => h("label", { class: "chip" }, h("input", { type: "radio", name: "st", checked: k === t.style, onchange: () => save({ style: k }) }), h("span", {}, n))))),
    words,
    h("form", { class: "field", onsubmit: async (e) => { e.preventDefault(); if (await save({ back_text: text.value.trim() }, true)) toast("기록을 고쳤어요"); } }, h("label", { class: "field" }, h("span", {}, "그날의 기록"), text), h("div", {}, h("button", { class: "btn line small" }, "기록 저장"))),
    h("div", {}, del))));
  fresh = null;
  watchCut();
}

/* ── 내 취향 ── */
async function prefs() {
  const p = await api("/prefs");
  const names = [0, 1, 2].map((i) => h("input", { type: "text", maxLength: 40, value: p.artists[i] || "", list: "artists", autocomplete: "off", "aria-label": `보고 싶은 가수 ${i + 1}`, placeholder: i ? "" : "가수 이름" }));
  const radio = (v, label) => h("label", { class: "chip" }, h("input", { type: "radio", name: "price", value: v, checked: p.price === v }), h("span", {}, label));
  const on = h("input", { type: "checkbox", checked: p.invites });
  show(h("form", { class: "make", onsubmit: async (e) => {
    e.preventDefault();
    try {
      await api("/prefs", "PUT", { artists: names.map((n) => n.value.trim()).filter(Boolean), price: e.target.elements.price.value, invites: on.checked });
      toast("저장했어요"); location.hash = "#/invite";
    } catch (err) { fail(err); }
  } }, h("h1", {}, "어떤 공연을 알려 드릴까요?"),
    h("datalist", { id: "artists" }, status.artists.map((a) => h("option", { value: a }))),
    h("fieldset", { class: "field" }, h("legend", {}, "보고 싶은 가수 ", h("em", {}, "3명까지, 부산 공연이 잡히면 가장 먼저 알려요")), h("div", { style: "display:grid;gap:8px;margin-top:8px" }, names)),
    h("fieldset", { class: "field" }, h("legend", {}, "가격"), h("div", { class: "chips", style: "margin-top:8px" }, radio("free", "무료만"), radio("under30000", "3만 원까지"), radio("any", "상관없음")), h("p", { class: "small-text mute", style: "margin-top:8px" }, "직접 고른 가수의 공연은 이 가격을 넘어도 가격과 함께 알려 드려요.")),
    h("fieldset", { class: "field" }, h("legend", {}, "초대장"), h("div", { class: "chips", style: "margin-top:8px" }, h("label", { class: "chip" }, on, h("span", {}, "부산 공연 초대장 받기"))), h("p", { class: "small-text mute", style: "margin-top:8px" }, "끄면 티켓 기록만 쓸 수 있어요.")),
    h("div", {}, h("button", { class: "btn main" }, "저장하기"))));
}

/* ── 길 찾기 ── */
async function route() {
  document.querySelector("dialog.player")?.close();
  const [, page = "", id] = location.hash.split("/");
  document.body.dataset.page = page;
  document.querySelectorAll(".top nav a").forEach((a) => { const on = a.hash === "#/" + (page === "t" ? "my" : page); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  try {
    status = await api("/status");
    if (page === "new") await newTicket(id);
    else if (page === "t") await view(id);
    else if (page === "prefs") await prefs();
    else if (page === "my") await myTickets();
    else if (page === "invite") await invites();
    else await home();
  } catch (e) {
    show(h("div", { class: "empty" }, h("h1", {}, "화면을 열지 못했어요"), h("p", { class: "error" }, e.message), h("button", { class: "btn", onclick: route }, "다시 열기")));
  }
}
addEventListener("hashchange", () => { if ($toast.querySelector("button")) $toast.classList.remove("on"); route(); });
route();
