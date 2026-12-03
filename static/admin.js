const POLL_INTERVAL_MS = 2000;

let hasLoadedOnce = false;
let latestLoadId = 0;

const messageCount = document.getElementById("messageCount");
const blockedCount = document.getElementById("blockedCount");
const llmRatio = document.getElementById("llmRatio");
const averageLatency = document.getElementById("averageLatency");
const userRows = document.getElementById("userRows");
const usersEmpty = document.getElementById("usersEmpty");
const usersUnknown = document.getElementById("usersUnknown");
const errorLine = document.getElementById("errorLine");
const resetButton = document.getElementById("resetButton");

function showError(text) {
  errorLine.textContent = text;
  errorLine.hidden = false;
}

function renderStats(stats) {
  messageCount.textContent = stats.message_count;
  blockedCount.textContent = stats.blocked_count;
  llmRatio.textContent = `${Math.round(stats.llm_called_ratio * 100)}%`;
  averageLatency.textContent = `${Math.round(stats.avg_latency_ms)} ms`;
}

function renderUsers(users) {
  const rows = [];
  for (const user of users) {
    const row = document.createElement("tr");
    const status = document.createElement("td");
    if (user.status === "정상") {
      status.className = "muted";
      status.textContent = "정상";
    } else {
      const badgeClass = user.status === "경고" ? "badge badge--warning" : "badge badge--danger";
      const badgeText = user.status === "경고" ? "⚠ 경고" : user.status;
      status.append(Object.assign(document.createElement("span"), { className: badgeClass, textContent: badgeText }));
    }
    const secondsLeft = getBanSecondsLeft(user.banned_until);
    row.append(
      Object.assign(document.createElement("td"), { textContent: user.user_id }),
      Object.assign(document.createElement("td"), { className: "muted", textContent: user.team }),
      Object.assign(document.createElement("td"), { className: "num", textContent: user.score }),
      status,
      Object.assign(document.createElement("td"), { className: secondsLeft ? "num" : "num muted", textContent: secondsLeft ? `${secondsLeft}초` : "-" }),
    );
    rows.push(row);
  }
  userRows.replaceChildren(...rows);
  usersEmpty.hidden = users.length > 0;
}

async function loadDashboard() {
  latestLoadId += 1;
  const loadId = latestLoadId;
  try {
    const [stats, users] = await Promise.all([requestJson("api/chat-stats"), requestJson("api/users")]);
    if (loadId !== latestLoadId) {
      return;
    }
    renderStats(stats);
    renderUsers(users);
    hasLoadedOnce = true;
    errorLine.hidden = true;
    usersUnknown.hidden = true;
  } catch {
    if (loadId !== latestLoadId) {
      return;
    }
    if (hasLoadedOnce) {
      showError("최신 정보를 불러오지 못해 마지막 내용을 보여 줍니다.");
    } else {
      showError(`대시보드를 불러오지 못했습니다. ${POLL_INTERVAL_MS / 1000}초 뒤 다시 시도합니다.`);
      usersUnknown.hidden = false;
    }
  }
}

async function resetAll() {
  // 초기화 전에 시작한 조회가 뒤늦게 끝나면 결과를 버립니다.
  // 초기화한 화면에 이전 내용이 다시 나타나지 않게 합니다.
  latestLoadId += 1;
  try {
    await requestJson("api/reset", { method: "POST" });
  } catch (error) {
    showError(error.message);
    return;
  }
  await loadDashboard();
}

resetButton.addEventListener("click", resetAll);
setInterval(loadDashboard, POLL_INTERVAL_MS);
loadDashboard();
