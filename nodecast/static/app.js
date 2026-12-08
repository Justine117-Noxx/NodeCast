const authView = document.getElementById("authView");
const workspaceView = document.getElementById("workspaceView");
const hostLockBtn = document.getElementById("hostLockBtn");
const leaveBtn = document.getElementById("leaveBtn");
const roleBadge = document.getElementById("roleBadge");
const lockBadge = document.getElementById("lockBadge");

const pinForm = document.getElementById("pinForm");
const pinInput = document.getElementById("pinInput");
const joinBtn = document.getElementById("joinBtn");
const authError = document.getElementById("authError");

const clipboardBox = document.getElementById("clipboardBox");
const clipboardStatus = document.getElementById("clipboardStatus");
const charCount = document.getElementById("charCount");
const copyClipboardBtn = document.getElementById("copyClipboardBtn");
const pushClipboardBtn = document.getElementById("pushClipboardBtn");

const dropZone = document.getElementById("dropZone");
const fileInput = document.getElementById("fileInput");
const fileList = document.getElementById("fileList");
const uploadProgressWrap = document.getElementById("uploadProgressWrap");
const uploadFileName = document.getElementById("uploadFileName");
const uploadPercent = document.getElementById("uploadPercent");
const uploadProgressFill = document.getElementById("uploadProgressFill");

let isHost = document.body.dataset.isHost === "true";
let sessionLocked = document.body.dataset.sessionLocked === "true";
let currentClipboardVersion = 0;
let isDirty = false;
let debounceTimer = null;
let pollTimer = null;

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatCountdown(seconds) {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function updateSessionControls() {
  roleBadge.textContent = isHost ? "HOST" : "CLIENT";
  roleBadge.classList.remove("hidden");

  if (sessionLocked) {
    lockBadge.classList.remove("hidden");
  } else {
    lockBadge.classList.add("hidden");
  }

  if (isHost) {
    hostLockBtn.classList.remove("hidden");
    leaveBtn.classList.add("hidden");
    if (sessionLocked) {
      hostLockBtn.textContent = "Unlock Session";
      hostLockBtn.classList.remove("btn-warning");
      hostLockBtn.classList.add("btn-unlock");
    } else {
      hostLockBtn.textContent = "Lock Session";
      hostLockBtn.classList.remove("btn-unlock");
      hostLockBtn.classList.add("btn-warning");
    }
  } else {
    hostLockBtn.classList.add("hidden");
    leaveBtn.classList.remove("hidden");
  }
}

function enterWorkspace() {
  authView.classList.add("hidden");
  workspaceView.classList.remove("hidden");
  updateSessionControls();
  fetchClipboard(true);
  fetchFiles();
  if (!pollTimer) {
    pollTimer = setInterval(() => {
      fetchClipboard(false);
      fetchFiles();
    }, 1000);
  }
}

function exitWorkspace(reasonMessage = "") {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
  workspaceView.classList.add("hidden");
  hostLockBtn.classList.add("hidden");
  leaveBtn.classList.add("hidden");
  roleBadge.classList.add("hidden");
  authView.classList.remove("hidden");
  pinInput.value = "";
  pinInput.focus();

  if (reasonMessage) {
    authError.textContent = reasonMessage;
    authError.classList.remove("hidden");
    lockBadge.classList.remove("hidden");
  }
}

pinForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  authError.classList.add("hidden");

  const res = await fetch("/api/auth", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin: pinInput.value }),
  });
  const data = await res.json();

  if (res.ok) {
    isHost = Boolean(data.is_host);
    sessionLocked = Boolean(data.session_locked);
    enterWorkspace();
    return;
  }

  authError.textContent = data.error || "Authentication failed.";
  authError.classList.remove("hidden");
  pinInput.value = "";

  if (data.session_locked) {
    lockBadge.classList.remove("hidden");
  }

  if (data.locked) {
    pinInput.disabled = true;
    joinBtn.disabled = true;
  }
});

hostLockBtn.addEventListener("click", async () => {
  const res = await fetch("/api/session/lock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ locked: !sessionLocked }),
  });
  const data = await res.json();
  if (res.ok) {
    sessionLocked = Boolean(data.session_locked);
    updateSessionControls();
  } else {
    alert(data.error || "Unable to change session lock state.");
  }
});

leaveBtn.addEventListener("click", async () => {
  await fetch("/api/logout", { method: "POST" });
  exitWorkspace();
});

async function fetchClipboard(force) {
  const res = await fetch("/api/clipboard");
  if (res.status === 423) {
    const data = await res.json();
    sessionLocked = true;
    exitWorkspace(data.error || "Session has been locked by the host.");
    return;
  }
  if (res.status === 401) {
    exitWorkspace();
    return;
  }
  const data = await res.json();
  if (typeof data.session_locked === "boolean") {
    sessionLocked = data.session_locked;
    updateSessionControls();
  }
  if (force || (!isDirty && data.version > currentClipboardVersion)) {
    clipboardBox.value = data.text;
    currentClipboardVersion = data.version;
    charCount.textContent = `${data.text.length} chars`;
    clipboardStatus.textContent = "Synced with host";
  }
}

async function pushClipboard() {
  const text = clipboardBox.value;
  clipboardStatus.textContent = "Syncing...";
  const res = await fetch("/api/clipboard", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (res.status === 423) {
    const data = await res.json();
    sessionLocked = true;
    exitWorkspace(data.error || "Session has been locked by the host.");
    return;
  }
  if (res.status === 401) {
    exitWorkspace();
    return;
  }
  const data = await res.json();
  currentClipboardVersion = data.version;
  isDirty = false;
  clipboardStatus.textContent = "Synced with host";
}

clipboardBox.addEventListener("input", () => {
  isDirty = true;
  charCount.textContent = `${clipboardBox.value.length} chars`;
  clipboardStatus.textContent = "Unsaved edits...";
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(pushClipboard, 400);
});

pushClipboardBtn.addEventListener("click", pushClipboard);

copyClipboardBtn.addEventListener("click", async () => {
  await navigator.clipboard.writeText(clipboardBox.value);
  copyClipboardBtn.textContent = "Copied!";
  setTimeout(() => {
    copyClipboardBtn.textContent = "Copy";
  }, 1500);
});

async function fetchFiles() {
  const res = await fetch("/api/files");
  if (res.status === 423) {
    const data = await res.json();
    sessionLocked = true;
    exitWorkspace(data.error || "Session has been locked by the host.");
    return;
  }
  if (res.status === 401) {
    exitWorkspace();
    return;
  }
  const data = await res.json();
  renderFileList(data.files || []);
}

function renderFileList(files) {
  if (!files.length) {
    fileList.innerHTML = `<p class="muted empty-state">No active files in this room yet.</p>`;
    return;
  }

  fileList.innerHTML = files
    .map(
      (f) => `
      <div class="file-item">
        <div class="file-info">
          <div class="file-name" title="${f.name}">${f.name}</div>
          <div class="file-meta">
            ${formatBytes(f.size_bytes)} • <span class="ttl-pill">Deletes in ${formatCountdown(f.expires_in_seconds)}</span>
          </div>
        </div>
        <a class="btn btn-secondary" href="/api/files/${encodeURIComponent(f.name)}">Download</a>
      </div>`
    )
    .join("");
}

function uploadFile(file) {
  if (!file) return;
  if (file.size > 50 * 1024 * 1024) {
    alert("File exceeds the 50 MB maximum limit.");
    return;
  }

  const formData = new FormData();
  formData.append("file", file);

  uploadFileName.textContent = `Uploading ${file.name}`;
  uploadPercent.textContent = "0%";
  uploadProgressFill.style.width = "0%";
  uploadProgressWrap.classList.remove("hidden");

  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/files", true);

  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) {
      const pct = Math.round((e.loaded / e.total) * 100);
      uploadPercent.textContent = `${pct}%`;
      uploadProgressFill.style.width = `${pct}%`;
    }
  };

  xhr.onload = () => {
    uploadProgressWrap.classList.add("hidden");
    if (xhr.status === 200) {
      fetchFiles();
    } else if (xhr.status === 423) {
      const err = JSON.parse(xhr.responseText || "{}");
      sessionLocked = true;
      exitWorkspace(err.error || "Session has been locked by the host.");
    } else {
      const err = JSON.parse(xhr.responseText || "{}");
      alert(err.error || "Upload failed.");
    }
  };

  xhr.onerror = () => {
    uploadProgressWrap.classList.add("hidden");
    alert("Network error during upload.");
  };

  xhr.send(formData);
}

dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) uploadFile(fileInput.files[0]);
  fileInput.value = "";
});

dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropZone.classList.add("drag-over");
});
dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-over"));
dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("drag-over");
  if (e.dataTransfer.files.length) uploadFile(e.dataTransfer.files[0]);
});

if (!workspaceView.classList.contains("hidden")) {
  enterWorkspace();
}