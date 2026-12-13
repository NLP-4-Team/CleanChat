async function requestJson(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("서버 응답을 받지 못했습니다. 연결 상태를 확인해 주세요.");
  }
  if (!response.ok) {
    throw new Error(`서버 오류(${response.status})가 발생했습니다. 발표자는 서버 로그를 확인해 주세요.`);
  }
  return response.json();
}

function getBanSecondsLeft(bannedUntil) {
  if (!bannedUntil) {
    return 0;
  }
  return Math.max(0, Math.ceil(bannedUntil - Date.now() / 1000));
}
