(() => {
  if (window.__ytFulltextPanelReady) return;
  window.__ytFulltextPanelReady = true;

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

  function ensurePanel() {
    let box = document.getElementById("yt-fulltext-panel");
    if (!box) {
      box = document.createElement("div");
      box.id = "yt-fulltext-panel";
      box.innerHTML = `
        <div class="yt-ft-title">YouTube 全文整理</div>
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
          if (resp && resp.ok) {
            setStatus(resp.message || "已提交");
          } else {
            setStatus("失败：" + ((resp && resp.error) || "未知错误"), true);
          }
        });
      });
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
