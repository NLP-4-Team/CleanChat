const FAIL_PREFIX = "판정 실패: ";
const URL_PATTERN = /https?:\/\//;

const banEndByUser = new Map();
const lastStatusByUser = new Map();
const messageById = new Map();
let isSending = false;
let isSenderBanned = false;
let lastCheckedSender = null;
let selectedMessageId = null;
let latestSyncId = 0;

const chatForm = document.getElementById("chatForm");
const messageInput = document.getElementById("messageInput");
const senderSelect = document.getElementById("senderSelect");
const teamSelect = document.getElementById("teamSelect");
const sendButton = document.getElementById("sendButton");
const chatLog = document.getElementById("chatLog");
const banNotice = document.getElementById("banNotice");
const judgementList = document.getElementById("judgementList");
const judgementEmpty = document.getElementById("judgementEmpty");
const detailPanel = document.getElementById("detailPanel");

function isFailedJudgement(judgement) {
  return judgement !== null && judgement.reason.startsWith(FAIL_PREFIX);
}

function formatTime(timestampSeconds) {
  return new Date(timestampSeconds * 1000).toTimeString().slice(0, 8);
}

function describeStages(result) {
  if (result.stage === "llm") {
    return ["정규화", "→ 필터 HOLD", "→ LLM"];
  }
  return ["정규화", result.tag === "차단" ? "→ 필터 BLOCK" : "→ 필터 PASS"];
}

function span(className, text) {
  return Object.assign(document.createElement("span"), { className, textContent: text });
}

function addUrlBreaks(text) {
  if (!URL_PATTERN.test(text)) {
    return [text];
  }
  const nodes = [];
  for (const part of text.split("/")) {
    if (nodes.length > 0) {
      nodes.push("/", document.createElement("wbr"));
    }
    nodes.push(part);
  }
  return nodes;
}

function speakerParts(userId, team) {
  return [span("team", team), " ", span("name", `${userId}:`)];
}

function badgeFor(result) {
  if (result.stage === "llm") {
    return result.judgement.verdict === "악성" ? span("badge badge--danger", "LLM 악성") : span("badge badge--neutral", "LLM 정상");
  }
  if (result.tag === "차단") {
    return span("badge badge--danger", "차단");
  }
  return null;
}

function messageBody(result, showWarning) {
  if (result.judgement === null || result.judgement.verdict !== "악성") {
    return addUrlBreaks(result.original_message);
  }
  const masked = span("nobr", "");
  const mask = span("mask", "");
  mask.setAttribute("aria-label", "가려진 메시지");
  masked.append(mask, span("blocked", "차단됨"));
  if (showWarning) {
    masked.append(span("warn", "⚠ 경고"));
  }
  return [masked];
}

function handleMessageClick(event) {
  selectMessage(event.currentTarget.dataset.messageId);
}

function addSystemLine(text) {
  chatLog.append(Object.assign(document.createElement("li"), { className: "line line--system", textContent: text }));
  chatLog.scrollTop = chatLog.scrollHeight;
}

function addErrorLine(text) {
  chatLog.append(Object.assign(document.createElement("li"), { className: "line line--error", textContent: text }));
  chatLog.scrollTop = chatLog.scrollHeight;
}

function addChatLine(message) {
  const { result } = message;
  const button = Object.assign(document.createElement("button"), { type: "button", className: "line line--new" });
  button.dataset.messageId = result.message_id;
  button.setAttribute("aria-pressed", "false");
  button.classList.toggle("line--plain", URL_PATTERN.test(result.original_message));
  const speaker = span("nobr", "");
  const badge = isFailedJudgement(result.judgement) ? null : badgeFor(result);
  if (badge) {
    speaker.append(badge, " ");
  }
  speaker.append(...speakerParts(result.user_id, result.team));
  button.append(speaker, " ", ...messageBody(result, message.showWarning));
  button.addEventListener("click", handleMessageClick);
  const item = document.createElement("li");
  item.append(button);
  chatLog.append(item);
  chatLog.scrollTop = chatLog.scrollHeight;
}

function addJudgementItem(message) {
  const { result } = message;
  const judgement = result.judgement;
  if (result.stage !== "llm" && (judgement === null || judgement.verdict !== "악성")) {
    return;
  }
  const button = Object.assign(document.createElement("button"), { type: "button", className: "queue__item" });
  button.dataset.messageId = result.message_id;
  button.setAttribute("aria-pressed", "false");
  const top = span("queue__top", "");
  const label = judgement.verdict === "악성" ? `${judgement.category}, 심각도 ${judgement.severity}` : "정상 판정";
  const badge = badgeFor(result);
  badge.classList.add("queue__badge");
  top.append(span("queue__label", label), badge);
  const who = span("queue__who", "");
  who.append(span("queue__time num", formatTime(message.sentAt)), span("team", result.team), " ", span("name", result.user_id));
  const text = span("queue__text", "");
  text.append(...messageBody(result, false));
  button.append(top, who, text);
  button.addEventListener("click", handleMessageClick);
  const item = document.createElement("li");
  item.append(button);
  judgementList.prepend(item);
  judgementEmpty.hidden = true;
}

function renderDetail(message) {
  const { result } = message;
  const judgement = result.judgement;
  const quote = Object.assign(document.createElement("p"), { className: "detail__quote" });
  quote.append(...speakerParts(result.user_id, result.team), " ", ...addUrlBreaks(result.original_message));

  const verdict = document.createElement("div");
  const verdictLine = Object.assign(document.createElement("p"), { className: "verdict" });
  if (judgement === null) {
    verdictLine.append(span("verdict__result verdict__result--pass", "통과"), span("verdict__note", "1차 필터에서 끝남"));
    verdict.append(verdictLine, Object.assign(document.createElement("p"), { className: "reason reason--muted", textContent: "판정, 분류, 심각도, 이유: 해당 없음" }));
  } else if (isFailedJudgement(judgement)) {
    verdictLine.append(span("verdict__result verdict__result--normal", "정상"), span("verdict__note", "판정 실패로 정상 처리"));
    verdict.append(
      verdictLine,
      Object.assign(document.createElement("p"), { className: "fail-note", textContent: judgement.reason }),
      Object.assign(document.createElement("p"), { className: "fail-default", textContent: "분류 없음, 심각도 0 (실패 시 기본값)" }),
    );
  } else {
    const resultClass = judgement.verdict === "악성" ? "verdict__result" : "verdict__result verdict__result--normal";
    verdictLine.append(
      span(resultClass, judgement.verdict),
      span("verdict__category", judgement.category),
      span("verdict__note nobr", `심각도 ${judgement.severity} / 5`),
    );
    verdict.append(verdictLine, Object.assign(document.createElement("p"), { className: "reason", textContent: judgement.reason }));
  }

  const stages = document.createElement("dd");
  for (const [index, stage] of describeStages(result).entries()) {
    stages.append(index > 0 ? " " : "", span("nobr", stage));
  }
  const latency = Object.assign(document.createElement("dd"), { className: "nobr num", textContent: `${result.latency_ms.toLocaleString()} ms` });
  const stageGroup = document.createElement("div");
  stageGroup.append(Object.assign(document.createElement("dt"), { textContent: "거친 단계" }), stages);
  const latencyGroup = document.createElement("div");
  latencyGroup.append(Object.assign(document.createElement("dt"), { textContent: "소요 시간" }), latency);
  const meta = Object.assign(document.createElement("dl"), { className: "meta" });
  meta.append(stageGroup, latencyGroup);

  detailPanel.replaceChildren(quote, verdict, meta);
}

function selectMessage(messageId) {
  selectedMessageId = messageId;
  for (const element of document.querySelectorAll("[data-message-id]")) {
    element.setAttribute("aria-pressed", String(element.dataset.messageId === selectedMessageId));
  }
  renderDetail(messageById.get(messageId));
}

function updateChatInput() {
  const sender = senderSelect.value;
  const secondsLeft = getBanSecondsLeft(banEndByUser.get(sender));
  const isBanned = secondsLeft > 0;
  messageInput.disabled = isSending || isBanned;
  sendButton.disabled = isSending || isBanned;
  messageInput.placeholder = isBanned ? `${secondsLeft}초 후 채팅 가능` : "메시지 보내기";
  if (isBanned && (sender !== lastCheckedSender || !isSenderBanned)) {
    banNotice.textContent = `${sender} 님은 ${secondsLeft}초 동안 채팅할 수 없습니다`;
  } else if (!isBanned && sender === lastCheckedSender && isSenderBanned) {
    banNotice.textContent = `${sender} 님이 다시 채팅할 수 있습니다`;
  }
  lastCheckedSender = sender;
  isSenderBanned = isBanned;
}

async function syncUserStates() {
  latestSyncId += 1;
  const syncId = latestSyncId;
  try {
    const users = await requestJson("api/users");
    if (syncId !== latestSyncId) {
      return;
    }
    banEndByUser.clear();
    lastStatusByUser.clear();
    for (const user of users) {
      banEndByUser.set(user.user_id, user.banned_until);
      lastStatusByUser.set(user.user_id, user.status);
    }
  } catch (error) {
    if (syncId === latestSyncId) {
      addErrorLine(error.message);
    }
  }
  updateChatInput();
}

async function sendChat(event) {
  event.preventDefault();
  updateChatInput();
  const text = messageInput.value.trim();
  if (!text || sendButton.disabled) {
    return;
  }
  const sentAt = Date.now() / 1000;
  const previousStatus = lastStatusByUser.get(senderSelect.value) ?? "정상";
  const pendingLine = Object.assign(document.createElement("li"), { className: "line line--new" });
  pendingLine.classList.toggle("line--plain", URL_PATTERN.test(text));
  pendingLine.append(...speakerParts(senderSelect.value, teamSelect.value), " ", ...addUrlBreaks(text), span("pending", "판정 중…"));
  chatLog.append(pendingLine);
  chatLog.scrollTop = chatLog.scrollHeight;
  isSending = true;
  updateChatInput();
  try {
    const result = await requestJson("api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: senderSelect.value, team: teamSelect.value, text, ts: sentAt }),
    });
    // 채팅 응답 뒤에 도착한 이전 유저 조회 결과는 버립니다.
    // 방금 받은 금지 정보를 옛 정보로 덮어쓰지 않게 합니다.
    latestSyncId += 1;
    pendingLine.remove();
    messageInput.value = "";
    if (result.sanction) {
      banEndByUser.set(result.user_id, result.sanction.banned_until);
      lastStatusByUser.set(result.user_id, result.sanction.status);
    }
    if (result.stage === "banned") {
      addSystemLine(`${result.user_id} 님은 ${getBanSecondsLeft(result.sanction.banned_until)}초 뒤 채팅할 수 있습니다`);
      return;
    }
    const status = lastStatusByUser.get(result.user_id) ?? "정상";
    const message = { result, sentAt, showWarning: previousStatus === "정상" && status !== "정상" };
    messageById.set(result.message_id, message);
    addChatLine(message);
    addJudgementItem(message);
  } catch (error) {
    pendingLine.remove();
    addErrorLine(error.message);
  } finally {
    isSending = false;
    updateChatInput();
    messageInput.focus();
  }
}

chatForm.addEventListener("submit", sendChat);
senderSelect.addEventListener("change", updateChatInput);
senderSelect.addEventListener("change", syncUserStates);
window.addEventListener("focus", syncUserStates);
setInterval(updateChatInput, 1000);
syncUserStates();
