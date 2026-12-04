(() => {
  if (window.__ytFulltextPanelReady) return;
  window.__ytFulltextPanelReady = true;

  let pollTimer = null;

  function canonicalUrl() {
    try {
      const u = new URL(location.href);
      if (u.hostname === "youtu.be") {
        const id = u.pathname.replace(/^\//, "").split("/")[0];
        return id ? `https://www.youtube.com/watch?v=${id}` : location.href;
      }
      if (u.pathname === "/watch" && u.searchParams.get("v")) {
        return `https://www.youtube.com/watch?v=${u.searchParams.get("v")}`;
      }
      const m = location.pathname.match(/\/(?:shorts|embed|live)\/([A-Za-z0-9_-]{11})/);
      if (m) return `https://www.youtube.com/watch?v=${m[1]}`;
    } catch (e) {}
    return location.href;
  }

  function isVideoPage() {
    const u = new URL(location.href);
    return (
      u.pathname === "/watch" ||
      u.hostname === "youtu.be" ||
      /\/shorts\/|\/embed\/|\/live\//.test(u.pathname)
    );
  }

  function setStatus(text, bad) {
    const el = document.getElementById("yt-ft-status");
    if (!el) return;
    el.textContent = text || "";
    el.style.color = bad ? "#ffb4b4" : "#d8e8fb";
  }

  function refreshCount() {
    chrome.runtime.sendMessage({ type: "queueCount" }, (resp) => {
      if (chrome.runtime.lastError || !resp || !resp.ok) return;
      const box = document.getElementById("yt-ft-count");
      if (box) box.textContent = `队列：${resp.count} 个`;
    });
  }

  function pollJob(jobId) {
    if (pollTimer) clearInterval(pollTimer);
    const tick = () => {
      chrome.runtime.sendMessage({ type: "jobStatus", job_id: jobId }, (resp) => {
        if (chrome.runtime.lastError || !resp || !resp.ok) return;
        const st = resp.status || {};
        const p = st.progress || {};
        let text = `任务 ${st.state} · ${st.done || 0}/${st.total || 0}`;
        if (p.message) text += " · " + p.message;
        let bad = false;
        if (st.state === "done") {
          clearInterval(pollTimer);
          pollTimer = null;
          const sync = st.obsidian_sync;
          text += " · 已完成";
          if (sync && sync.ok) text += `，已同步 ${(sync.files || []).length} 篇到 Obsidian`;
          else if (sync && !sync.skipped) {
            text += "，Obsidian 同步失败：" + sync.error;
            bad = true;
          }
          refreshCount();
        }
        setStatus(text, bad);
      });
    };
    tick();
    pollTimer = setInterval(tick, 2000);
  }

  function ensurePanel() {
    let box = document.getElementById("yt-fulltext-panel");
    if (!box) {
      box = document.createElement("div");
      box.id = "yt-fulltext-panel";
      box.innerHTML = `
        <div class="yt-ft-title">YouTube 全文整理</div>
        <div class="yt-ft-count" id="yt-ft-count"></div>
        <div class="yt-ft-buttons">
          <button type="button" data-act="sync">同步链接到网页</button>
          <button type="button" data-act="run" class="yt-ft-primary">一键转文字</button>
        </div>
        <div class="yt-ft-status" id="yt-ft-status"></div>
      `;
      document.body.appendChild(box);
      box.addEventListener("click", (event) => {
        const btn = event.target.closest("button[data-act]");
        if (!btn) return;
        const act = btn.dataset.act;
        setStatus("处理中…");
        chrome.runtime.sendMessage({ type: act, url: canonicalUrl() }, (resp) => {
          if (chrome.runtime.lastError) {
            setStatus("插件通信失败：" + chrome.runtime.lastError.message, true);
            return;
          }
          if (!resp || !resp.ok) {
            setStatus("失败：" + ((resp && resp.error) || "未知错误"), true);
            return;
          }
          setStatus(resp.message || "已提交");
          refreshCount();
          if (act === "run" && resp.job_id) pollJob(resp.job_id);
        });
      });
      refreshCount();
    }
    box.style.display = isVideoPage() ? "block" : "none";
    if (isVideoPage() && !document.getElementById("yt-ft-status").textContent) {
      setStatus("就绪");
    }
  }

  ensurePanel();
  window.addEventListener("yt-navigate-finish", () => setTimeout(ensurePanel, 200));
  window.addEventListener("popstate", () => setTimeout(ensurePanel, 300));
})();
