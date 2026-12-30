"use strict";

(() => {
  const api = `${API}api/community/`;
  const topic = new URLSearchParams(location.search).get("topic");
  const validTopic = topic === null || /^[1-9]\d{0,18}$/.test(topic);
  let session = null, accountFailed = false, clientLoading = false, googleScript = null;
  let post = null, items = [], next = null, fetching = false, loadError = "", editing = false;
  let accountMessage = "", writeMessage = "", renaming = false, firstName = false;
  const IMAGE_MAX = 5 * 1024 * 1024, IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];
  let imageName = "", imagePreview = "", imageBusy = false, imageMessage = "";
  const messages = {
    load: ["게시판을 불러오지 못했습니다.", "Could not load discussions."],
    missing: ["이 토론이 없거나 삭제되었습니다.", "This discussion does not exist or has been removed."],
    google: ["Google 로그인을 완료하지 못했습니다. 다시 시도해 주세요.", "Could not complete Google sign-in. Please try again."],
    expired: ["로그인이 만료되었습니다. 다시 로그인하세요.", "Your sign-in expired. Sign in again."],
    save: ["요청을 완료하지 못했습니다. 게시판을 확인한 뒤 다시 시도하세요.", "The request could not be confirmed. Check the board before trying again."],
    limit: ["작성 한도에 도달했습니다. 나중에 다시 시도하세요.", "You have reached the posting limit. Try again later."],
    invalid: ["내용과 글자 수를 확인하세요.", "Check the text and its length."],
    posted: ["댓글을 게시했습니다.", "Reply posted."],
    renamed: ["이름을 저장했습니다.", "Your name was saved."],
    aliasTaken: ["이미 쓰는 이름이거나 사이트·운영자로 보일 수 있는 이름입니다. 다른 이름을 고르세요.",
      "That name is taken or could be mistaken for the site or its moderators. Choose another."],
    aliasInvalid: ["2~20자의 한글·영문·숫자로 정하세요. 사이에 공백·_·-·.을 넣을 수 있습니다.",
      "Use 2–20 letters or numbers. Spaces, _, - and . are allowed in between."],
    aliasLimit: ["이름은 하루 3번까지 바꿀 수 있습니다. 내일 다시 시도하세요.", "You can change your name 3 times a day. Try again tomorrow."],
    imageType: ["PNG·JPEG·WEBP·GIF 사진만 올릴 수 있습니다.", "Only PNG, JPEG, WEBP or GIF photos can be attached."],
    imageSize: ["사진은 5MB까지 올릴 수 있습니다.", "A photo can be up to 5 MB."],
    imageUploading: ["사진을 올리는 중…", "Uploading the photo…"],
    imageReady: ["사진을 붙였습니다. 글을 게시하면 함께 올라갑니다.", "Photo attached. It goes up with your discussion."],
    imageWait: ["사진을 다 올린 뒤에 게시하세요.", "Wait for the photo to finish uploading."],
    imageFailed: ["사진을 올리지 못했습니다. 빼고 다시 골라 주세요.", "The photo could not be uploaded. Remove it and choose again."],
  };
  const text = key => key ? t(...messages[key]) : "";
  const topicUrl = id => `community.html?topic=${encodeURIComponent(id)}`;
  // 서버가 주는 사진 주소는 사이트 안 경로다. 토스 미니앱처럼 API 주소가 다른 곳에서도 열리게 앞에 붙인다.
  const media = path => !path ? "" : /^(?:blob:|data:|https?:)/.test(path) ? path : `${API.replace(/\/$/, "")}${path}`;
  const send = (path, method, data) => getJSON(api + path, {method, cache: "no-store",
    ...(data ? {headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)} : {})}, 15000);

  function account() {
    const member = session?.member;
    $("#memberTitle").textContent = member || t("토론 참여하기", "Join the discussion");
    $(".forum-account").classList.toggle("is-named", !!member && !!session.named);
    $("#memberNote").textContent = accountFailed ? t("로그인 상태를 확인하지 못했습니다.", "Could not check your sign-in status.") :
      !session ? t("불러오는 중") : member ? (session.named ? t("이 이름으로 글과 댓글이 공개됩니다.", "Your posts and replies appear under this name.")
        : t("자동으로 정해진 이름입니다. '이름 바꾸기'로 직접 정할 수 있습니다.", "This name was assigned automatically. Use Change name to pick your own.")) :
      session.google_client_id ? t("누구나 읽을 수 있습니다. Google 로그인 후 전용 별칭으로 작성하세요.", "Anyone can read. Sign in with Google to post under a community alias.") :
      t("누구나 읽을 수 있습니다. Google 로그인 설정 전에는 글쓰기가 열리지 않습니다.", "Discussions are public. Posting opens once Google sign-in is configured.");
    $("#signIn").hidden = !session?.google_client_id || !!member || !!$("#googleButton").childElementCount;
    for (const id of ["#signIn", "#signOut", "#withdraw", "#renameBtn"]) $(id).disabled = clientLoading;
    $("#signOut").hidden = $("#withdraw").hidden = !member;
    $("#renameBtn").hidden = !member || renaming;
    $("#renameBtn").setAttribute("aria-expanded", String(renaming && !!member));
    $("#aliasForm").hidden = !member || !renaming;
    $("#aliasAsk").hidden = !firstName;
    $("#aliasCancel").textContent = firstName ? t("나중에", "Later") : t("취소", "Cancel");
    $("#aliasInput").placeholder = t("예: 여의도 개미", "e.g. Seoul Value");
    $("#retrySession").hidden = !accountFailed;
    $("#accountStatus").textContent = text(accountMessage);
    $("#newTopic").hidden = !member || topic !== null;
    $("#newTopic").setAttribute("aria-expanded", String(editing && !!member));
    $("#topicForm").hidden = !member || !editing || topic !== null;
    $("#replyForm").hidden = !member || !post;
    $("#writeStatus").textContent = text(writeMessage);
  }
  // ---------- 글 사진: 고른 그림을 바로 올리고, 올린 이름을 글에 함께 보낸다 ----------
  function paintImage() {
    const has = !!imagePreview;
    $("#imagePreview").hidden = !has;
    $("#imageDrop").hidden = has;  // 고른 사진이 있으면 고르는 칸 대신 미리보기를 보여 준다
    if (has) $("#imagePreviewImg").src = imagePreview;
    $("#imagePreviewImg").alt = t("글에 붙일 사진", "Photo for your discussion");
    $("#imageRemove").hidden = imageBusy;
    $("#imageStatus").textContent = text(imageMessage);
  }
  function clearImage() {
    if (imagePreview.startsWith("blob:")) URL.revokeObjectURL(imagePreview);
    imageName = imagePreview = imageMessage = "";
    imageBusy = false;
    $("#topicImage").value = "";  // 같은 사진을 다시 골라도 바뀐 것으로 알게
    paintImage();
  }
  async function attach(file) {
    if (!file || imageBusy) return;
    if (!IMAGE_TYPES.includes(file.type)) { imageMessage = "imageType"; paintImage(); return; }
    if (file.size > IMAGE_MAX) { imageMessage = "imageSize"; paintImage(); return; }
    clearImage();
    const local = URL.createObjectURL(file);
    imagePreview = local; imageBusy = true; imageMessage = "imageUploading";
    paintImage(); account();
    try {
      const body = new FormData();
      body.append("file", file, file.name || "photo");  // 브라우저가 Content-Type 경계를 붙인다
      const r = await getJSON(`${api}uploads`, {method: "POST", body, cache: "no-store"}, 60000);
      if (r.ok) {
        imageName = r.data.name;
        URL.revokeObjectURL(local); imagePreview = media(r.data.url); imageMessage = "imageReady";
      } else {
        imageMessage = ({401: "expired", 413: "imageSize", 415: "imageType", 429: "limit"})[r.status] || "imageFailed";
        if (r.status === 401) await checkSession();
      }
    } catch (e) { console.warn("Community image:", e.message); imageMessage = "imageFailed"; }
    finally { imageBusy = false; paintImage(); account(); }
  }
  async function checkSession() {
    try {
      const r = await send("session", "GET");
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      session = r.data; accountFailed = false;
    } catch (e) { console.warn("Community session:", e.message); session = null; accountFailed = true; }
    account();
  }
  function meta(item) {
    const when = new Date(item.created * 1000);
    return h("p", {class: "forum-meta"}, item.author, item.official ? [" ", h("span", {class: "forum-badge", text: t("자동 게시", "Auto post")})] : "",
      " · ", h("time", {datetime: when.toISOString(),
      text: when.toLocaleString(t("ko-KR", "en-US"), {dateStyle: "medium", timeStyle: "short"})}));
  }
  // 자동 글은 한국어·영어를 같이 갖고 있어 화면 언어에 맞춰 고른다(회원 글은 쓴 그대로)
  const titleOf = (item) => (language !== "ko" && item.title_en) || item.title;
  const bodyOf = (item) => (language !== "ko" && item.body_en) || item.body;
  function board() {
    const inTopic = topic !== null;
    $("#allTopics").hidden = !inTopic;
    $("#boardHeading").hidden = inTopic;
    $("#thread").replaceChildren(...(post ? [
      h("h2", {text: titleOf(post)}), meta(post), h("p", {class: "forum-body", text: bodyOf(post)}),
      post.image_url ? h("figure", {class: "forum-photo"}, h("img", {src: media(post.image_url),
        alt: t("글에 붙인 사진", "Photo attached to this discussion"), loading: "lazy", decoding: "async"})) : "",
      h("a", {class: "small", href: `mailto:wontopiaaa@gmail.com?subject=Workers%20Terminal%20community%20topic%20${post.id}`,
        text: t("운영자에게 신고", "Report to moderator")}),
      h("h3", {text: t("댓글 · 최신순", "Replies · newest first")})] : []));
    $("#discussionList").replaceChildren(...items.map(item => inTopic
      ? h("article", {class: "forum-item"}, meta(item), h("p", {class: "forum-body", text: item.body}))
      : h("article", {class: "forum-item"}, h("a", {href: topicUrl(item.id), text: titleOf(item)}), meta(item),
        h("small", {text: t(`댓글 ${item.replies}개`, `${item.replies} ${item.replies === 1 ? "reply" : "replies"}`)}),
        item.image_url ? h("a", {class: "forum-thumb", href: topicUrl(item.id), tabindex: "-1", "aria-hidden": "true"},
          h("img", {src: media(item.image_url), alt: "", loading: "lazy", decoding: "async"})) : "")));
    $("#boardStatus").textContent = loadError ? text(loadError) : fetching ? t("불러오는 중") : items.length ? "" : inTopic
      ? t("아직 댓글이 없습니다.", "No replies yet.") : t("아직 토론이 없습니다. 첫 주제를 열어 보세요.", "No discussions yet. Start the first one.");
    $("#boardRetry").hidden = loadError !== "load";
    $("#older").hidden = next === null || !!loadError;
    $("#older").disabled = fetching;
    account();
  }
  async function load(append = false) {
    if (fetching) return;
    if (!validTopic) { loadError = "missing"; board(); return; }
    const path = topic !== null ? `topics/${topic}` : "topics", keepKey = `community:${path}`;
    const use = (data) => {
      const page = topic !== null ? data.replies : data;
      if (topic !== null) post = data.topic;
      items = append ? [...items, ...page.items] : page.items; next = page.next;
    };
    // 첫 쪽은 아래 메뉴로 갔다 돌아왔을 때 이 탭에서 막 받아 둔 것부터 보여 준다(새로 받으면 다시 그림)
    const kept = !append && !items.length && keptJSON(keepKey);
    if (kept && Array.isArray((topic !== null ? kept.replies : kept)?.items)) use(kept);
    fetching = true; loadError = ""; board();
    try {
      const cursor = append && next !== null ? `?before=${next}` : "";
      const r = await send(path + cursor, "GET");
      if (!r.ok) {
        loadError = topic !== null && [404, 422].includes(r.status) ? "missing" : "load";
        if (loadError === "missing") { post = null; items = []; next = null; }
      } else {
        use(r.data);
        if (!append) keepJSON(keepKey, r.data);
      }
    } catch (e) { console.warn("Community board:", e.message); loadError = "load"; }
    finally { fetching = false; board(); }
  }
  function loadGoogle() {
    if (window.google?.accounts?.id) return Promise.resolve(window.google.accounts.id);
    if (!googleScript) googleScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.async = true; script.src = "https://accounts.google.com/gsi/client";
      const fail = () => { clearTimeout(timer); script.remove(); googleScript = null; reject(new Error("Google sign-in unavailable")); };
      const timer = setTimeout(fail, 15000);
      script.onerror = fail;
      script.onload = () => { clearTimeout(timer); if (window.google?.accounts?.id) resolve(window.google.accounts.id); else fail(); };
      document.head.append(script);
    });
    return googleScript;
  }
  async function finishLogin({credential}) {
    clientLoading = true; $("#googleButton").replaceChildren(); account();
    try {
      const r = await send("login", "POST", {credential});
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      session.member = r.data.member; session.named = r.data.named; accountMessage = ""; writeMessage = "";
      if (!r.data.named) openRename(true);  // 처음 들어온 회원: 바로 이름부터 정하게(건너뛸 수 있음)
    } catch (e) { console.warn("Community login:", e.message); accountMessage = "google"; }
    finally { clientLoading = false; account(); if (renaming) $("#aliasInput").focus(); }
  }
  function openRename(first = false) {
    renaming = true; firstName = first; accountMessage = "";
    $("#aliasInput").value = first ? "" : session?.member || "";
    account();
    $("#aliasInput").focus();
  }
  function closeRename() {
    renaming = false; firstName = false; account();
    $("#renameBtn").focus();
  }
  $("#renameBtn").addEventListener("click", () => openRename(false));
  $("#aliasCancel").addEventListener("click", closeRename);
  $("#aliasInput").addEventListener("input", () => {  // 고쳐 쓰기 시작하면 지난 오류는 지운다
    if (accountMessage.startsWith("alias")) { accountMessage = ""; account(); }
  });
  $("#aliasForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const controls = event.currentTarget.querySelector("fieldset"), alias = $("#aliasInput").value.trim();
    if (controls.disabled) return;
    if ([...alias].length < 2) { accountMessage = "aliasInvalid"; account(); return; }
    controls.disabled = true; accountMessage = ""; account();
    try {
      const r = await send("profile", "PUT", {alias});
      if (r.ok) {
        session.member = r.data.member; session.named = r.data.named;
        accountMessage = "renamed"; renaming = false; firstName = false;
        load();  // 지난 글·댓글의 이름도 새 이름으로
      } else {
        accountMessage = ({401: "expired", 409: "aliasTaken", 422: "aliasInvalid", 429: "aliasLimit"})[r.status] || "save";
        if (r.status === 401) { renaming = false; await checkSession(); }
      }
    } catch (e) { console.warn("Community name:", e.message); accountMessage = "save"; }
    finally {
      controls.disabled = false; account();
      if (renaming) $("#aliasInput").focus(); else if (!$("#renameBtn").hidden) $("#renameBtn").focus();
    }
  });
  $("#signIn").addEventListener("click", async () => {
    clientLoading = true; accountMessage = ""; account();
    try {
      const google = await loadGoogle(), r = await send("challenge", "POST");
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      google.initialize({client_id: session.google_client_id, nonce: r.data.nonce, callback: finishLogin, auto_select: false});
      const dark = (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
      google.renderButton($("#googleButton"), {type: "standard", size: "large", locale: language === "zh" ? "zh_CN" : language, theme: dark ? "filled_black" : "outline"});
    } catch (e) { console.warn("Community sign-in:", e.message); accountMessage = "google"; }
    finally { clientLoading = false; account(); }
  });
  async function leave(remove) {
    if (remove && !window.confirm(t("탈퇴하면 내 글과 댓글, 내 글에 달린 댓글이 삭제됩니다. 되돌릴 수 없습니다.",
      "Delete your membership, your posts and replies, including replies to your topics? This cannot be undone."))) return;
    clientLoading = true; accountMessage = ""; account();
    try {
      const r = await send(remove ? "membership" : "logout", remove ? "DELETE" : "POST");
      if (!r.ok && r.status !== 401) throw new Error(`HTTP ${r.status}`);
      location.replace("community.html");
    } catch (e) { console.warn("Community account:", e.message); accountMessage = "save"; }
    finally { clientLoading = false; account(); }
  }
  $("#signOut").addEventListener("click", () => leave(false));
  $("#withdraw").addEventListener("click", () => leave(true));
  $("#retrySession").addEventListener("click", checkSession);
  $("#newTopic").addEventListener("click", () => {
    editing = !editing; writeMessage = "";
    if (editing) { imageMessage = ""; paintImage(); } else clearImage();  // 쓰다가 닫으면 고른 사진도 버린다
    account();
    if (editing) $("#topicTitle").focus();
  });
  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget, controls = form.querySelector("fieldset");
    if (controls.disabled) return;
    const creating = form.id === "topicForm";
    if (creating && imageBusy) { imageMessage = "imageWait"; paintImage(); return; }
    if (creating && imagePreview && !imageName) { imageMessage = imageMessage || "imageFailed"; paintImage(); return; }
    const data = creating ? {title: $("#topicTitle").value.trim(), body: $("#topicBody").value.trim()} : {body: $("#replyBody").value.trim()};
    if (!data.body || (creating && !data.title)) { writeMessage = "invalid"; account(); return; }
    if (creating && imageName) data.image = imageName;  // 사진을 안 붙인 글은 예전 그대로 보낸다
    controls.disabled = true; writeMessage = ""; account();
    try {
      const r = await send(creating ? "topics" : `topics/${topic}/replies`, "POST", data);
      if (r.ok) {
        if (creating) location.assign(topicUrl(r.data.id));
        else { form.reset(); writeMessage = "posted"; await load(); }
      } else {
        writeMessage = ({401: "expired", 404: "missing", 422: "invalid", 429: "limit"})[r.status] || "save";
        if (r.status === 401) await checkSession();
      }
    } catch (e) { console.warn("Community write:", e.message); writeMessage = "save"; }
    finally { controls.disabled = false; account(); }
  }
  for (const form of [$("#topicForm"), $("#replyForm")]) form.addEventListener("submit", submit);
  // 사진 고르기: 눌러서 고르기 · 끌어다 놓기 · 미리보기에서 빼기
  $("#topicImage").addEventListener("change", (event) => attach(event.target.files[0]));
  $("#imageRemove").addEventListener("click", () => { clearImage(); account(); });
  const drop = $("#imageDrop");
  for (const type of ["dragenter", "dragover"]) drop.addEventListener(type, (event) => {
    event.preventDefault(); drop.classList.add("is-over");
  });
  for (const type of ["dragleave", "dragend", "drop"]) drop.addEventListener(type, (event) => {
    event.preventDefault(); drop.classList.remove("is-over");
  });
  drop.addEventListener("drop", (event) => attach(event.dataTransfer?.files?.[0]));
  $("#boardRetry").addEventListener("click", () => load(items.length > 0 && next !== null));
  $("#older").addEventListener("click", () => load(true));
  // Ask AI 예시 질문: 토론 거리가 되는 오늘 장 정리
  window.ptAskSamples = () => [t("오늘 한국 증시 마감을 세 줄로 요약해 줘", "Summarize today's Korean market close in three lines"),
    t("이번 주 외국인 수급에서 눈에 띄는 점은?", "What stands out in foreign investor flows this week?")];
  function paint() {
    document.title = t("커뮤니티 · worker's terminal", "Korean Stock Market Community — Investor Discussions · Worker's Terminal");
    board();
    paintImage();
  }
  document.addEventListener("pt:language", paint);
  paint(); checkSession(); load();
})();
