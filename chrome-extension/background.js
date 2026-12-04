const BASE = "http://127.0.0.1:8765";

function serviceHint(error) {
  const text = String((error && error.message) || error || "");
  if (/Failed to fetch|NetworkError|ERR_CONNECTION/i.test(text)) {
    return "连不上本地服务（127.0.0.1:8765）。请先启动桌面 App，或运行 ./service.sh start";
  }
  return text;
}

async function callApi(path, options) {
  const resp = await fetch(BASE + path, options);
  const text = await resp.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch (e) {
    data = { raw: text };
  }
  if (!resp.ok) {
    throw new Error(data.error || data.details?.join?.("；") || `HTTP ${resp.status}`);
  }
  return data;
}

function openResultPage(jobId) {
  chrome.tabs.create({ url: `${BASE}/?job=${encodeURIComponent(jobId)}` });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.set({ baseUrl: BASE });
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.type !== "string") return false;

  if (msg.type === "sync") {
    chrome.tabs.create({ url: `${BASE}/?url=${encodeURIComponent(msg.url || "")}` });
    sendResponse({ ok: true, message: "已打开转换网页，链接已填好" });
    return false;
  }

  if (msg.type === "run") {
    (async () => {
      try {
        const data = await callApi("/api/one-click", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ urls: [msg.url], settings: {} })
        });
        openResultPage(data.job_id);
        const failed = data.errors && data.errors.length ? `；${data.errors.join("；")}` : "";
        sendResponse({
          ok: true,
          job_id: data.job_id,
          message: `任务已提交：${data.job_id}${failed}`
        });
      } catch (err) {
        sendResponse({ ok: false, error: serviceHint(err) });
      }
    })();
    return true; // 异步回包
  }

  if (msg.type === "probeHealth") {
    (async () => {
      try {
        await callApi("/api/network");
        sendResponse({ ok: true });
      } catch (err) {
        sendResponse({ ok: false, error: serviceHint(err) });
      }
    })();
    return true;
  }

  return false;
});
