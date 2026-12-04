const BASE = "http://127.0.0.1:8765";
let currentUrl = "";
let pollTimer = null;

const $ = (id) => document.getElementById(id);

function setStatus(text, kind) {
  const box = $("status");
  box.textContent = text || "";
  box.className = kind || "";
}

function isYouTube(url) {
  try {
    const u = new URL(url);
    return /youtube\.com$|youtu\.be$/.test(u.hostname);
  } catch (e) {
    return false;
  }
}

function refreshCount() {
  chrome.runtime.sendMessage({ type: "queueCount" }, (resp) => {
    if (chrome.runtime.lastError || !resp || !resp.ok) return;
    $("count").textContent = `队列：${resp.count} 个`;
  });
}

function send(type) {
  setStatus("处理中…");
  chrome.runtime.sendMessage({ type, url: currentUrl }, (resp) => {
    if (chrome.runtime.lastError) {
      setStatus("插件通信失败：" + chrome.runtime.lastError.message, "error");
      return;
    }
    if (!resp || !resp.ok) {
      setStatus("失败：" + ((resp && resp.error) || "未知错误"), "error");
      return;
    }
    setStatus(resp.message || "已提交", "ok");
    refreshCount();
    if (type === "run" && resp.job_id) pollJob(resp.job_id);
  });
}

async function pollJob(jobId) {
  if (pollTimer) clearInterval(pollTimer);
  const tick = async () => {
    try {
      const r = await fetch(`${BASE}/api/status/${encodeURIComponent(jobId)}`);
      const st = await r.json();
      const p = st.progress || {};
      const sync = st.obsidian_sync;
      let text = `任务 ${st.state} · ${st.done || 0}/${st.total || 0}`;
      if (p.message) text += " · " + p.message;
      let kind = "";
      if (st.state === "done") {
        clearInterval(pollTimer);
        pollTimer = null;
        kind = "ok";
        text += " · 已完成";
        if (sync && sync.ok) text += `；已同步 ${(sync.files || []).length} 篇到 Obsidian`;
        else if (sync && !sync.skipped) text += "；Obsidian 同步失败：" + sync.error;
      } else if (sync && !sync.ok && !sync.skipped) {
        kind = "error";
        text += "；Obsidian 同步失败：" + sync.error;
      }
      setStatus(text, kind);
    } catch (e) {
      setStatus("状态读取失败：" + e.message, "error");
    }
  };
  await tick();
  pollTimer = setInterval(tick, 1500);
}

chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
  currentUrl = tabs[0] && tabs[0].url ? tabs[0].url : "";
  $("url").textContent = currentUrl || "未读取到当前页面";
  const ok = isYouTube(currentUrl);
  $("syncBtn").disabled = !ok;
  $("runBtn").disabled = !ok;
  if (!ok) setStatus("请先在 YouTube 视频页打开本插件", "error");
  else setStatus("就绪");
});

refreshCount();
$("syncBtn").addEventListener("click", () => send("sync"));
$("runBtn").addEventListener("click", () => send("run"));
