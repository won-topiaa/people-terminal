"use strict";

(async function () {
  if (TOSS) return;
  let availability;
  try {
    const response = await fetch("/api/ask/status", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    availability = await response.json();
  } catch (error) {
    console.warn("AI assistant status unavailable", error);
    return;
  }
  if (!availability.enabled) return;

  let history = [], busy = false, errorCode = "";
  const ERRORS = ["not_configured", "invalid_input", "provider_error", "incomplete_response", "invalid_response"];
  const POSITION = "pt.askPosition", MARGIN = 8;
  const launcher = h("button", { type: "button", class: "ask-launch", "aria-expanded": "false", "aria-controls": "askPanel" });
  const title = h("h2"), subtitle = h("p", { class: "ask-sub" }), notice = h("p", { class: "ask-notice" });
  const move = h("button", { type: "button", class: "ask-move" }, icon("grip"));
  const close = h("button", { type: "button", class: "ask-close", onclick: () => open(false) }, icon("x"));
  const clear = h("button", { type: "button", class: "ask-clear", onclick: () => {
    history = []; log.replaceChildren(); errorCode = ""; paint(); input.focus();
  } });
  const log = h("div", { class: "ask-log", role: "log", "aria-live": "polite", "aria-relevant": "additions text" });
  const input = h("textarea", { maxlength: "800", rows: "2" });
  const submit = h("button", { type: "submit", class: "ask-submit" });
  const status = h("p", { class: "ask-status", role: "status" });
  const examples = h("div", { class: "ask-examples" });
  const form = h("form", { class: "ask-form" }, input, submit);
  const head = h("header", { class: "ask-head" }, move, h("div", null, title, subtitle), clear, close);
  const panel = h("section", { id: "askPanel", class: "ask-panel", hidden: true, "aria-labelledby": "askTitle" },
    head, notice, examples, log, status, form);
  title.id = "askTitle";
  const wrapper = h("div", { class: "ask-widget" }, launcher, panel);
  document.body.append(wrapper);

  function open(on) {
    panel.hidden = !on;
    launcher.setAttribute("aria-expanded", String(on));
    if (on) { restore(); input.focus(); } else launcher.focus();
  }
  launcher.addEventListener("click", () => open(panel.hidden));

  // 머리줄을 끌어 옮긴다. 화면 밖으로 못 나가게 막고, 위치는 이 브라우저에 기억한다(두 번 누르면 원래 자리).
  function place(x, y) {
    const { width, height } = panel.getBoundingClientRect();
    panel.classList.add("moved");
    panel.style.left = `${Math.round(Math.min(Math.max(MARGIN, x), Math.max(MARGIN, innerWidth - width - MARGIN)))}px`;
    panel.style.top = `${Math.round(Math.min(Math.max(MARGIN, y), Math.max(MARGIN, innerHeight - height - MARGIN)))}px`;
  }
  function save() {
    try { localStorage.setItem(POSITION, JSON.stringify({ x: parseFloat(panel.style.left), y: parseFloat(panel.style.top) })); }
    catch (_) { /* position still applies on this page */ }
  }
  function restore() {
    if (panel.classList.contains("moved")) return place(parseFloat(panel.style.left), parseFloat(panel.style.top));
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(POSITION) || "null"); } catch (_) { /* default position */ }
    if (Number.isFinite(saved?.x) && Number.isFinite(saved?.y)) place(saved.x, saved.y);
  }
  function reset() {
    panel.classList.remove("moved");
    panel.style.left = panel.style.top = "";
    try { localStorage.removeItem(POSITION); } catch (_) { /* nothing saved */ }
  }
  const handle = (target) => !target.closest("button") || target.closest(".ask-move");
  let drag = null;
  head.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !handle(event.target)) return;
    const rect = panel.getBoundingClientRect();
    drag = { id: event.pointerId, dx: event.clientX - rect.left, dy: event.clientY - rect.top };
    head.setPointerCapture(event.pointerId);
    head.classList.add("dragging");
    event.preventDefault();
  });
  head.addEventListener("pointermove", (event) => {
    if (drag?.id === event.pointerId) place(event.clientX - drag.dx, event.clientY - drag.dy);
  });
  const stop = (event) => {
    if (drag?.id !== event.pointerId) return;
    drag = null;
    head.classList.remove("dragging");
    if (panel.classList.contains("moved")) save();
  };
  head.addEventListener("pointerup", stop);
  head.addEventListener("pointercancel", stop);
  head.addEventListener("dblclick", (event) => { if (handle(event.target)) reset(); });
  move.addEventListener("keydown", (event) => {
    const step = event.shiftKey ? 40 : 10;
    const [dx, dy] = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key] || [];
    if (dx === undefined) return;
    event.preventDefault();
    const rect = panel.getBoundingClientRect();
    place(rect.left + dx, rect.top + dy);
    save();
  });
  const keepInside = () => { if (!panel.hidden && !drag && panel.classList.contains("moved")) restore(); };
  addEventListener("resize", keepInside);
  new ResizeObserver(keepInside).observe(panel);
  function paint() {
    launcher.textContent = t("✦ AI에게 질문", "✦ Ask AI");
    title.textContent = t("시장에 대해 물어보세요", "Ask about the market");
    subtitle.textContent = t("Claude Haiku · 로컬 시험", "Claude Haiku · local preview");
    notice.textContent = t("질문과 최근 대화, 사이트 자료가 Anthropic에 전송되며 웹 검색에 사용될 수 있습니다. 민감한 정보는 입력하지 마세요. 답변은 투자 조언이 아니며 오류가 있을 수 있습니다.",
      "Your question, recent conversation and site data are sent to Anthropic and may be used for web search. Don't enter sensitive information. Answers may be wrong and are not investment advice.");
    close.setAttribute("aria-label", t("닫기", "Close"));
    move.setAttribute("aria-label", t("대화창 이동 (방향키)", "Move chat (arrow keys)"));
    move.title = t("끌어서 이동 · 두 번 누르면 원래 자리", "Drag to move · double-click to reset");
    clear.textContent = t("대화 지우기", "Clear");
    input.placeholder = t("종목이나 시황을 질문해 보세요", "Ask about a stock or the market");
    input.setAttribute("aria-label", input.placeholder);
    submit.textContent = busy ? t("답변 중…", "Thinking…") : t("보내기", "Send");
    input.disabled = busy || !availability.configured;
    submit.disabled = busy || !availability.configured;
    clear.disabled = busy;
    const errors = {
      not_configured: t("Anthropic API 키를 로컬 환경에 설정해 주세요.", "Configure an Anthropic API key locally."),
      invalid_input: t("질문을 800자 이내로 입력해 주세요.", "Enter a question of up to 800 characters."),
      provider_error: t("AI 연결에 실패했습니다. API 키, 사용 권한, 웹 검색 설정을 확인한 뒤 다시 시도해 주세요.",
        "AI request failed. Check the API key, account access and web search settings, then try again."),
      incomplete_response: t("AI 답변이 완료되지 않았습니다. 다시 시도해 주세요.", "The AI response was incomplete. Please try again."),
      invalid_response: t("AI 답변을 읽지 못했습니다. 다시 시도해 주세요.", "The AI response could not be read. Please try again."),
      network: t("서버에 연결하지 못했습니다. 다시 시도해 주세요.", "Could not connect to the server. Please try again."),
    };
    status.textContent = !availability.configured ? errors.not_configured : (errors[errorCode] || "");
    const samples = [t("오늘 코스피는 어땠나요?", "How did KOSPI do today?"),
      t("삼성전자에 영향을 줄 주요 이슈는?", "What are the key issues for Samsung Electronics?")];
    examples.replaceChildren(...samples.map((sample) => h("button", { type: "button", disabled: busy || !availability.configured,
      onclick: () => { input.value = sample; input.focus(); }, text: sample })));
  }
  document.addEventListener("pt:language", paint);
  paint();

  const progressText = {
    thinking: () => t("답변 준비 중…", "Preparing answer…"),
    web_search: () => t("웹 검색 중…", "Searching the web…"),
    stock: () => t("종목 자료 확인 중…", "Checking stock data…"),
  };
  const plain = (text) => text.replaceAll("**", "").replace(/^#{1,6}\s+/gm, "");
  const uniqueSources = (sources) => [...new Map(sources.map((source) => [source.url, source])).values()];

  function finish(answer, body, data) {
    body.textContent = plain(data.parts.map((part) => part.text).join(""));
    if (data.market_as_of) answer.append(h("small", { text: t(`사이트 자료 생성: ${stampText(data.market_as_of) || data.market_as_of}`,
      `Site snapshot generated: ${stampText(data.market_as_of) || data.market_as_of}`) }));
    if (data.web_search_failed) answer.append(h("p", { class: "ask-warning",
      text: t("웹 검색 일부가 실패했습니다. 최신 정보가 빠졌을 수 있습니다.", "Some web searches failed; recent information may be missing.") }));
    const cited = uniqueSources(data.parts.flatMap((part) => part.citations || []));
    const groups = [
      [t("웹 검색 출처", "Web sources"), cited],
      [t("검색한 웹 결과", "Web search results"), cited.length ? [] : uniqueSources(data.search_results || [])],
      [t("사용한 종목 자료", "Stock data provided"), uniqueSources(data.site_sources || [])],
    ].filter(([, sources]) => sources.length);
    const count = groups.reduce((sum, [, sources]) => sum + sources.length, 0);
    if (count) answer.append(h("details", { class: "ask-sources" },
      h("summary", { text: t(`출처 보기 (${count})`, `Sources (${count})`) }),
      ...groups.map(([label, sources]) => h("div", { class: "ask-citations" }, h("span", { text: label }),
        ...sources.map((source) => link(source.url, null, `${source.title}${source.as_of ? ` · ${source.as_of}` : ""}`))))));
    return body.textContent;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || busy || !availability.configured) return;
    const turns = [...history.slice(-6), { role: "user", content: question }];
    busy = true; errorCode = ""; paint();
    const asked = h("div", { class: "ask-message ask-user", text: question });
    const progress = h("p", { class: "ask-progress", text: progressText.thinking() });
    const body = h("p", { class: "ask-text" });
    const answer = h("div", { class: "ask-message ask-answer", "aria-busy": "true" }, progress, body);
    log.append(asked, answer);
    log.scrollTop = log.scrollHeight;
    let streamed = "", data = null, ok = false;
    const receive = (line) => {
      if (!line.trim()) return;
      const message = JSON.parse(line);
      const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
      if (message.type === "text" && typeof message.text === "string") {
        streamed += message.text;
        body.textContent = plain(streamed);
        progress.hidden = true;
      } else if (message.type === "status") {
        progress.textContent = (progressText[message.status] || progressText.thinking)();
        progress.hidden = false;
      } else if (message.type === "done") data = message;
      else if (message.type === "error") errorCode = ERRORS.includes(message.error) ? message.error : "provider_error";
      if (atBottom) log.scrollTop = log.scrollHeight;
    };
    try {
      const response = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: turns, language }) });
      if (!response.ok) {
        const failure = await response.json().catch(() => ({}));
        errorCode = ERRORS.includes(failure.error) ? failure.error : "provider_error";
        return;
      }
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        const lines = buffer.split("\n");
        buffer = lines.pop();
        lines.forEach(receive);
        if (done) { receive(buffer); break; }
      }
      if (errorCode) return;
      if (!data || !Array.isArray(data.parts)) { errorCode = "incomplete_response"; return; }
      progress.remove();
      const reply = finish(answer, body, data);
      if (!reply.trim()) { errorCode = "invalid_response"; return; }
      answer.setAttribute("aria-busy", "false");
      history.push({ role: "user", content: question }, { role: "assistant", content: reply.slice(0, 8000) });
      input.value = "";
      ok = true;
    } catch (error) {
      console.warn("AI assistant request failed", error);
      errorCode = "network";
    } finally {
      if (!ok) { asked.remove(); answer.remove(); }
      busy = false; paint();
    }
  });
})();
