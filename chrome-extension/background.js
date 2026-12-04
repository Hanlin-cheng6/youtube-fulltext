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

function jsonPost(path, body) {
  return callApi(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {})
  });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.set({ baseUrl: BASE });
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg.type !== "string") return false;

  // 同步链接：只加入本机队列，不打开任何新标签页，用户继续留在 YouTube
  if (msg.type === "sync") {
    (async () => {
      try {
        const data = await jsonPost("/api/queue/add", { urls: [msg.url] });
        await chrome.storage.local.set({ lastJobId: null });
        sendResponse({
          ok: true,
          count: data.count,
          message: `已加入队列（共 ${data.count} 个），继续看视频吧`
        });
      } catch (err) {
        sendResponse({ ok: false, error: serviceHint(err) });
      }
    })();
    return true;
  }

  // 一键转文字：取队列里全部链接统一开跑，不打开结果页
  if (msg.type === "run") {
    (async () => {
      try {
        const queue = await callApi("/api/queue");
        if (!queue.count) {
          // 队列为空时，把当前视频作为唯一任务，避免点了没反应
          await jsonPost("/api/queue/add", { urls: [msg.url] });
        }
        const data = await jsonPost("/api/one-click", { use_queue: true, settings: {} });
        await chrome.storage.local.set({ lastJobId: data.job_id });
        const failed = data.errors && data.errors.length ? `；${data.errors.join("；")}` : "";
        sendResponse({
          ok: true,
          job_id: data.job_id,
          count: (data.items || []).length,
          message: `已开始转 ${(data.items || []).length} 个视频${failed}`
        });
      } catch (err) {
        sendResponse({ ok: false, error: serviceHint(err) });
      }
    })();
    return true;
  }

  // 悬浮面板轮询任务状态：由 background 代发，绕开 YouTube 页的跨域限制
  if (msg.type === "jobStatus") {
    (async () => {
      try {
        const st = await callApi("/api/status/" + encodeURIComponent(msg.job_id));
        sendResponse({ ok: true, status: st });
      } catch (err) {
        sendResponse({ ok: false, error: serviceHint(err) });
      }
    })();
    return true;
  }

  if (msg.type === "queueCount") {
    (async () => {
      try {
        const data = await callApi("/api/queue");
        sendResponse({ ok: true, count: data.count });
      } catch (err) {
        sendResponse({ ok: false, error: serviceHint(err) });
      }
    })();
    return true;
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
