const { core, event, dialog } = window.__TAURI__;
const { invoke } = core;

const linkInput = document.getElementById("linkInput");
const linkHint = document.getElementById("linkHint");
const pasteBtn = document.getElementById("pasteBtn");
const historyBtn = document.getElementById("historyBtn");
const historyPopover = document.getElementById("historyPopover");
const historyList = document.getElementById("historyList");
const clearHistoryBtn = document.getElementById("clearHistoryBtn");
const fetchBtn = document.getElementById("fetchBtn");

const clipboardBanner = document.getElementById("clipboardBanner");
const clipboardUseBtn = document.getElementById("clipboardUseBtn");
const clipboardCloseBtn = document.getElementById("clipboardCloseBtn");

const rpcInput = document.getElementById("rpcInput");
const secretInput = document.getElementById("secretInput");
const advToggleBtn = document.getElementById("advToggleBtn");
const advPanel = document.getElementById("advPanel");
const dirInput = document.getElementById("dirInput");
const splitInput = document.getElementById("splitInput");
const testRpcBtn = document.getElementById("testRpcBtn");

const expirePill = document.getElementById("expirePill");
const refreshBtn = document.getElementById("refreshBtn");
const searchInput = document.getElementById("searchInput");
const searchClearBtn = document.getElementById("searchClearBtn");
const fileTbody = document.getElementById("fileTbody");
const emptyState = document.getElementById("emptyState");
const selectAllBtn = document.getElementById("selectAllBtn");
const selectionSummary = document.getElementById("selectionSummary");
const exportBtn = document.getElementById("exportBtn");
const exportMenu = document.getElementById("exportMenu");
const pushBtn = document.getElementById("pushBtn");

const themeSelect = document.getElementById("themeSelect");
const brandIcon = document.getElementById("brandIcon");
const updateBadge = document.getElementById("updateBadge");
const progressTrack = document.getElementById("progressTrack");
const progressBar = document.getElementById("progressBar");
const logView = document.getElementById("logView");

let filesData = [];
let checkedRows = new Set();
let rowStatuses = [];
let isBusy = false;
let pushTotal = 0;
let pushDone = 0;
let succeededRows = new Set();
let lastClipboardUrl = "";
let ignoredClipboardUrl = "";
let expireAtMs = 0;
let expireTimer = null;
let lastFetchedUrl = "";

const LINK_PREFIX = "https://1drv.ms/";
const LINK_TTL_MS = 60 * 60 * 1000;

function nowTime() {
  return new Date().toTimeString().slice(0, 8);
}

function appendLog(msg) {
  const line = document.createElement("div");
  line.className = "log-line";
  line.textContent = `[${nowTime()}] ${msg}`;
  logView.appendChild(line);
  logView.scrollTop = logView.scrollHeight;
}

function formatSize(bytes) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(2)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

function isValidLink(text) {
  const t = text.trim();
  return t.startsWith(LINK_PREFIX) && t.length > LINK_PREFIX.length;
}

function resolveTheme(theme) {
  if (theme === "dark" || theme === "light") return theme;
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function applyTheme(theme, save = false) {
  const resolved = resolveTheme(theme);
  document.documentElement.setAttribute("data-theme", resolved);
  brandIcon.src = resolved === "dark" ? "icons/dark.png" : "icons/light.png";
  invoke("set_app_icon", { theme: resolved }).catch((err) => {
    appendLog(`切换任务栏图标失败: ${err}`);
  });
  if (save) {
    invoke("save_ui_config", { cfg: { icon_theme: theme } }).catch((err) => {
      appendLog(`保存界面设置失败: ${err}`);
    });
  }
}

function getAria2ConfigFromInputs() {
  return {
    rpc: rpcInput.value.trim(),
    secret: secretInput.value.trim(),
    dir: dirInput.value.trim(),
    split: splitInput.value.trim(),
  };
}

function updateLinkValidation() {
  const text = linkInput.value.trim();
  const valid = isValidLink(text);
  fetchBtn.disabled = isBusy || !valid;
  if (!text) {
    linkHint.textContent = "支持的链接格式：https://1drv.ms/*";
    linkHint.className = "hint";
  } else if (!valid) {
    linkHint.textContent = "请输入有效的 OneDrive 个人版短链接（以 https://1drv.ms/ 开头）";
    linkHint.className = "hint err";
  } else {
    linkHint.textContent = "链接格式正确，点击“获取文件列表”开始解析";
    linkHint.className = "hint ok";
  }
}

function startExpireCountdown() {
  if (expireTimer) clearInterval(expireTimer);
  expireAtMs = Date.now() + LINK_TTL_MS;
  expirePill.classList.remove("hidden", "warn", "expired");
  refreshBtn.classList.remove("hidden");

  const tick = () => {
    const remain = Math.max(0, expireAtMs - Date.now());
    const mins = Math.floor(remain / 60000);
    const secs = Math.floor((remain % 60000) / 1000);
    if (remain === 0) {
      expirePill.textContent = "直链已过期，请刷新";
      expirePill.className = "expire-pill expired";
      clearInterval(expireTimer);
      expireTimer = null;
    } else {
      expirePill.textContent = `直链约剩 ${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
      expirePill.className = remain < 10 * 60 * 1000 ? "expire-pill warn" : "expire-pill";
    }
  };
  tick();
  expireTimer = setInterval(tick, 1000);
}

function setBusy(busy) {
  isBusy = busy;
  linkInput.disabled = busy;
  pasteBtn.disabled = busy;
  historyBtn.disabled = busy;
  refreshBtn.disabled = busy;
  testRpcBtn.disabled = busy;
  fetchBtn.disabled = busy || !isValidLink(linkInput.value);
  if (busy) {
    selectAllBtn.disabled = true;
    exportBtn.disabled = true;
    pushBtn.disabled = true;
    exportMenu.classList.add("hidden");
  } else {
    progressTrack.classList.add("hidden");
    progressBar.classList.remove("indeterminate");
    progressBar.style.width = "0%";
    updateSelectionSummary();
  }
}

function getVisibleRowIndices() {
  const keyword = searchInput.value.trim().toLowerCase();
  const indices = [];
  filesData.forEach((item, idx) => {
    const displayName = (item.rel_path || item.name || "").toLowerCase();
    if (!keyword || displayName.includes(keyword)) {
      indices.push(idx);
    }
  });
  return indices;
}

function updateSelectionSummary() {
  const total = filesData.length;
  const visible = getVisibleRowIndices();
  const keyword = searchInput.value.trim();
  const count = checkedRows.size;
  let totalBytes = 0;
  for (const idx of checkedRows) {
    totalBytes += filesData[idx]?.size || 0;
  }
  const hasChecked = count > 0;
  const visibleAllChecked = visible.length > 0 && visible.every((i) => checkedRows.has(i));
  selectAllBtn.disabled = isBusy || visible.length === 0;
  selectAllBtn.textContent = keyword
    ? visibleAllChecked
      ? "取消筛选全选"
      : "全选筛选结果"
    : visibleAllChecked
      ? "取消全选"
      : "全选";
  exportBtn.disabled = isBusy || !hasChecked;
  pushBtn.disabled = isBusy || !hasChecked;

  if (total === 0) {
    selectionSummary.textContent = "未选择文件";
  } else if (count === 0) {
    selectionSummary.textContent = keyword
      ? `筛选出 ${visible.length} / ${total} 个文件`
      : `共 ${total} 个文件，未选择`;
  } else {
    selectionSummary.textContent = `已选 ${count} / ${total} · ${formatSize(totalBytes)}`;
  }
}

function setStatusCell(row, text, kind = "muted") {
  rowStatuses[row] = { text, kind };
  const cell = document.getElementById(`status-${row}`);
  if (cell) {
    cell.textContent = text;
    cell.className = `col-status status-${kind}`;
  }
}

function renderTable() {
  fileTbody.innerHTML = "";
  const keyword = searchInput.value.trim().toLowerCase();
  emptyState.classList.toggle("hidden", filesData.length > 0);
  searchClearBtn.classList.toggle("hidden", !keyword);

  filesData.forEach((item, idx) => {
    const tr = document.createElement("tr");
    const displayName = item.rel_path || item.name || "unnamed";
    if (keyword && !displayName.toLowerCase().includes(keyword)) {
      tr.classList.add("hidden");
    }

    const tdCheck = document.createElement("td");
    tdCheck.className = "col-check";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = checkedRows.has(idx);
    cb.addEventListener("change", () => {
      if (cb.checked) checkedRows.add(idx);
      else checkedRows.delete(idx);
      updateSelectionSummary();
    });
    tdCheck.appendChild(cb);

    const tdName = document.createElement("td");
    tdName.textContent = displayName;

    const tdSize = document.createElement("td");
    tdSize.className = "col-size";
    tdSize.textContent = formatSize(item.size || 0);

    const st = rowStatuses[idx] || { text: "待处理", kind: "muted" };
    const tdStatus = document.createElement("td");
    tdStatus.id = `status-${idx}`;
    tdStatus.className = `col-status status-${st.kind}`;
    tdStatus.textContent = st.text;

    const tdOp = document.createElement("td");
    tdOp.className = "col-op";
    const copyBtn = document.createElement("button");
    copyBtn.className = "copy-link-btn";
    copyBtn.textContent = "复制";
    copyBtn.title = "复制直链";
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(item.raw_url);
        copyBtn.textContent = "已复制";
        copyBtn.classList.add("copied");
        setTimeout(() => {
          copyBtn.textContent = "复制";
          copyBtn.classList.remove("copied");
        }, 1200);
      } catch (err) {
        appendLog(`复制失败: ${err}`);
      }
    });
    tdOp.appendChild(copyBtn);

    tr.append(tdCheck, tdName, tdSize, tdStatus, tdOp);
    fileTbody.appendChild(tr);
  });
}

function filterTable() {
  const keyword = searchInput.value.trim().toLowerCase();
  searchClearBtn.classList.toggle("hidden", !keyword);
  const rows = fileTbody.querySelectorAll("tr");
  rows.forEach((tr, idx) => {
    const item = filesData[idx];
    const displayName = (item?.rel_path || item?.name || "").toLowerCase();
    tr.classList.toggle("hidden", Boolean(keyword) && !displayName.includes(keyword));
  });
  updateSelectionSummary();
}

async function handleFetch(overrideUrl = null) {
  const url = (overrideUrl ?? linkInput.value).trim();
  if (!isValidLink(url)) return;
  if (overrideUrl) {
    linkInput.value = url;
    updateLinkValidation();
  }
  historyPopover.classList.add("hidden");
  clipboardBanner.classList.add("hidden");

  filesData = [];
  checkedRows.clear();
  rowStatuses = [];
  renderTable();
  setBusy(true);
  progressTrack.classList.remove("hidden");
  progressBar.classList.add("indeterminate");
  appendLog(`正在解析分享链接: ${url}`);

  try {
    const items = await invoke("fetch_files", { shareUrl: url });
    filesData = items;
    lastFetchedUrl = url;
    rowStatuses = items.map(() => ({ text: "待处理", kind: "muted" }));
    renderTable();
    if (items.length > 0) {
      const totalBytes = items.reduce((acc, f) => acc + (f.size || 0), 0);
      appendLog(`已获取 ${items.length} 个文件，总大小 ${formatSize(totalBytes)}。`);
      startExpireCountdown();
    } else {
      appendLog("未获取到任何文件。");
    }
  } catch (err) {
    appendLog(`获取文件列表失败: ${err}`);
  } finally {
    setBusy(false);
  }
}

async function handleTestRpc() {
  const cfg = getAria2ConfigFromInputs();
  if (!cfg.rpc) {
    appendLog("请输入 Aria2 RPC 地址。");
    return;
  }
  testRpcBtn.disabled = true;
  appendLog("正在测试 Aria2 RPC 连接...");
  try {
    const ver = await invoke("test_aria2", { config: cfg });
    appendLog(`Aria2 连接成功 (v${ver})`);
  } catch (err) {
    appendLog(`Aria2 连接失败: ${err}`);
  } finally {
    testRpcBtn.disabled = false;
  }
}

async function handlePush() {
  if (checkedRows.size === 0) return;
  const cfg = getAria2ConfigFromInputs();
  if (!cfg.rpc) {
    appendLog("请输入 Aria2 RPC 地址。");
    return;
  }

  const tasks = Array.from(checkedRows)
    .sort((a, b) => a - b)
    .map((row) => ({ row, item: filesData[row] }));

  succeededRows = new Set();
  pushTotal = tasks.length;
  pushDone = 0;
  setBusy(true);
  progressTrack.classList.remove("hidden");
  progressBar.classList.remove("indeterminate");
  progressBar.style.width = "0%";
  appendLog(`开始推送 ${tasks.length} 个文件到 Aria2...`);

  try {
    const summary = await invoke("push_to_aria2", { tasks, config: cfg });
    if (summary.abort_reason) {
      appendLog(`推送中止: ${summary.abort_reason}（成功 ${summary.success}，失败 ${summary.fail}）`);
    } else {
      appendLog(`推送完成：成功 ${summary.success} 个，失败 ${summary.fail} 个。`);
    }

    if (summary.success > 0) {
      const saved = await invoke("load_aria2_config");
      const changed =
        !saved ||
        saved.rpc !== cfg.rpc ||
        saved.secret !== cfg.secret ||
        (saved.dir || "") !== cfg.dir ||
        (saved.split || "") !== cfg.split;
      if (changed) {
        const shouldSave = await dialog.confirm(
          `是否保存当前的 Aria2 配置？\nRPC地址: ${cfg.rpc}`,
          { title: "保存配置", kind: "info" }
        );
        if (shouldSave) {
          await invoke("save_aria2_config", { cfg });
          appendLog("Aria2 配置已保存。");
        }
      }
      for (const row of succeededRows) {
        checkedRows.delete(row);
      }
      renderTable();
    }
  } catch (err) {
    appendLog(`推送失败: ${err}`);
  } finally {
    setBusy(false);
  }
}

async function handleExport(format) {
  exportMenu.classList.add("hidden");
  if (checkedRows.size === 0) return;
  const rows = Array.from(checkedRows).sort((a, b) => a - b);

  let content = "";
  let defaultPath = "直链.txt";
  if (format === "aria2") {
    defaultPath = "aria2_downloads.txt";
    content = rows
      .map((row) => {
        const item = filesData[row];
        const name = (item.rel_path || item.name || "unnamed").trim();
        return `${item.raw_url}\n  out=${name}\n`;
      })
      .join("\n");
  } else {
    content = rows
      .map((row) => {
        const item = filesData[row];
        const name = (item.rel_path || item.name || "unnamed").trim();
        const sizeMb = ((item.size || 0) / 1024 / 1024).toFixed(2);
        return `文件名：${name}\n大小：${sizeMb}MB\n直链：${item.raw_url}\n`;
      })
      .join("\n");
  }

  try {
    const savePath = await dialog.save({
      defaultPath,
      filters: [{ name: "文本文件", extensions: ["txt"] }],
    });
    if (!savePath) return;
    await invoke("write_export_file", { path: savePath, content });
    const tip =
      format === "aria2"
        ? `已导出 Aria2 输入文件（可执行 aria2c -i "${savePath}"）：${savePath}`
        : `已导出 ${rows.length} 个文件的直链到 ${savePath}`;
    appendLog(tip);
    await dialog.message("请注意：直链有效期约 1 小时，超时后请点击“刷新直链”重新获取！", {
      title: "导出成功",
      kind: "info",
    });
    checkedRows.clear();
    renderTable();
    updateSelectionSummary();
  } catch (err) {
    appendLog(`导出失败: ${err}`);
  }
}

function handleSelectAll() {
  const visible = getVisibleRowIndices();
  if (visible.length === 0) return;
  const allChecked = visible.every((i) => checkedRows.has(i));
  visible.forEach((i) => {
    if (allChecked) checkedRows.delete(i);
    else checkedRows.add(i);
  });
  renderTable();
  updateSelectionSummary();
}

async function renderHistory() {
  historyList.innerHTML = "";
  const entries = await invoke("load_history");
  if (!entries.length) {
    historyList.innerHTML = `<div class="history-empty">暂无解析记录</div>`;
    return;
  }
  entries.forEach((entry) => {
    const el = document.createElement("div");
    el.className = "history-item";
    const dt = entry.timestamp ? new Date(entry.timestamp * 1000).toLocaleString() : "";
    const urlDiv = document.createElement("div");
    urlDiv.className = "history-url";
    urlDiv.textContent = entry.url;
    const metaDiv = document.createElement("div");
    metaDiv.className = "history-meta";
    metaDiv.textContent = `${entry.count} 个文件 · ${formatSize(entry.total_size || 0)} · ${dt}`;
    el.append(urlDiv, metaDiv);
    el.addEventListener("click", () => handleFetch(entry.url));
    historyList.appendChild(el);
  });
}

async function checkClipboard() {
  try {
    if (!navigator.clipboard?.readText) return;
    const text = (await navigator.clipboard.readText()).trim();
    if (
      isValidLink(text) &&
      text !== linkInput.value.trim() &&
      text !== ignoredClipboardUrl &&
      !isBusy
    ) {
      lastClipboardUrl = text;
      clipboardBanner.classList.remove("hidden");
    }
  } catch {
    // 剪贴板权限未授予时静默忽略
  }
}

async function init() {
  await event.listen("push-progress", (e) => {
    const { row, success, message } = e.payload;
    pushDone += 1;
    if (pushTotal > 0) {
      progressBar.style.width = `${Math.min(100, Math.round((pushDone / pushTotal) * 100))}%`;
    }
    if (success) {
      succeededRows.add(row);
      setStatusCell(row, `已推送 (${message})`, "success");
    } else {
      setStatusCell(row, `失败: ${message}`, "error");
      appendLog(`推送失败 [${row + 1}]: ${message}`);
    }
  });

  try {
    const uiCfg = await invoke("load_ui_config");
    const theme = uiCfg?.icon_theme || "auto";
    themeSelect.value = theme;
    applyTheme(theme, false);
  } catch {
    applyTheme("auto", false);
  }

  try {
    const ariaCfg = await invoke("load_aria2_config");
    if (ariaCfg) {
      rpcInput.value = ariaCfg.rpc || "";
      secretInput.value = ariaCfg.secret || "";
      dirInput.value = ariaCfg.dir || "";
      splitInput.value = ariaCfg.split || "";
      appendLog("已自动加载已保存的 Aria2 配置。");
    }
  } catch (err) {
    appendLog(`加载配置失败: ${err}`);
  }

  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if (themeSelect.value === "auto") {
        applyTheme("auto", false);
      }
    });
  }

  linkInput.addEventListener("input", updateLinkValidation);
  pasteBtn.addEventListener("click", async () => {
    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (text) {
        linkInput.value = text;
        updateLinkValidation();
      }
    } catch (err) {
      appendLog(`读取剪贴板失败: ${err}`);
    }
  });
  clipboardUseBtn.addEventListener("click", () => {
    if (lastClipboardUrl) handleFetch(lastClipboardUrl);
  });
  clipboardCloseBtn.addEventListener("click", () => {
    ignoredClipboardUrl = lastClipboardUrl;
    clipboardBanner.classList.add("hidden");
  });
  window.addEventListener("focus", checkClipboard);

  historyBtn.addEventListener("click", async (e) => {
    e.stopPropagation();
    const willOpen = historyPopover.classList.contains("hidden");
    if (willOpen) {
      await renderHistory();
    }
    historyPopover.classList.toggle("hidden");
  });
  clearHistoryBtn.addEventListener("click", async () => {
    await invoke("clear_history");
    await renderHistory();
  });

  advToggleBtn.addEventListener("click", () => {
    advPanel.classList.toggle("hidden");
  });

  refreshBtn.addEventListener("click", () => {
    if (lastFetchedUrl) handleFetch(lastFetchedUrl);
  });

  fetchBtn.addEventListener("click", () => handleFetch());
  testRpcBtn.addEventListener("click", handleTestRpc);
  searchInput.addEventListener("input", filterTable);
  searchClearBtn.addEventListener("click", () => {
    searchInput.value = "";
    filterTable();
  });
  selectAllBtn.addEventListener("click", handleSelectAll);
  exportBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    exportMenu.classList.toggle("hidden");
  });
  exportMenu.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("click", () => handleExport(btn.dataset.format));
  });
  pushBtn.addEventListener("click", handlePush);
  themeSelect.addEventListener("change", () => {
    const t = themeSelect.value;
    applyTheme(t, true);
    const label = resolveTheme(t) === "dark" ? "深色" : "浅色";
    appendLog(`已切换为${label}主题与图标`);
  });

  document.addEventListener("click", (e) => {
    if (!historyPopover.contains(e.target) && e.target !== historyBtn) {
      historyPopover.classList.add("hidden");
    }
    if (!exportMenu.contains(e.target) && e.target !== exportBtn) {
      exportMenu.classList.add("hidden");
    }
  });

  // 静默检查更新
  invoke("check_update")
    .then((info) => {
      if (info && info.latest && info.url) {
        updateBadge.textContent = `新版 ${info.latest}`;
        updateBadge.href = info.url;
        updateBadge.classList.remove("hidden");
      }
    })
    .catch(() => {});

  appendLog("就绪：请输入 OneDrive 个人版分享链接（https://1drv.ms/...）并点击获取。");
  checkClipboard();
}

init();
