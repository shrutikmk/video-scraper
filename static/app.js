let videoCount = 0;
let activeJobs = 0;

const urlInput = document.getElementById("url-input");
const loadBtn = document.getElementById("load-btn");
const clearBtn = document.getElementById("clear-btn");
const loadStatus = document.getElementById("load-status");
const videosSection = document.getElementById("videos-section");
const videosCount = document.getElementById("videos-count");
const videoCards = document.getElementById("video-cards");
const downloadEverythingBtn = document.getElementById("download-everything-btn");
const transcribeBtn = document.getElementById("transcribe-btn");
const transcribeFileInput = document.getElementById("transcribe-file-input");
const transcribeDropzone = document.getElementById("transcribe-dropzone");
const transcribeProgress = document.getElementById("transcribe-progress");
const transcribeProgressLabel = document.getElementById("transcribe-progress-label");
const transcribeProgressBar = document.getElementById("transcribe-progress-bar");
const transcribeResults = document.getElementById("transcribe-results");
const transcribeResultsTitle = document.getElementById("transcribe-results-title");
const transcribeStatus = document.getElementById("transcribe-status");
const cookiesModal = document.getElementById("cookies-modal");
const cookiesModalClose = document.getElementById("cookies-modal-close");
const cookiesFileInput = document.getElementById("cookies-file-input");
const cookiesUploadBtn = document.getElementById("cookies-upload-btn");
const cookiesUploadStatus = document.getElementById("cookies-upload-status");

/* ---------- helpers ---------- */

function apiErrorMessage(data, fallback = "Request failed") {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail.message === "string") return detail.message;
  return fallback;
}

function responseNeedsCookies(data) {
  const detail = data?.detail;
  return Boolean(detail && typeof detail === "object" && detail.cookies_required);
}

function setStatus(el, text, type = "") {
  el.textContent = text;
  el.classList.remove("hidden", "loading", "error", "success");
  if (type) el.classList.add(type);
}

function clearStatus(el) {
  el.textContent = "";
  el.classList.add("hidden");
  el.classList.remove("loading", "error", "success");
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function formatSeconds(total) {
  const s = Math.floor(total);
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(secs).padStart(2, "0");
  return hours ? `${hours}:${mm}:${ss}` : `${minutes}:${ss}`;
}

function parseUrls(text) {
  const seen = new Set();
  const urls = [];
  for (const raw of text.split(/[\n,]+/)) {
    const url = raw.trim();
    if (!url || seen.has(url)) continue;
    seen.add(url);
    urls.push(url);
  }
  return urls;
}

function updateVideosCount() {
  const count = videoCards.children.length;
  videosSection.classList.toggle("hidden", count === 0);
  videosCount.textContent = count === 1 ? "1 video" : `${count} videos`;
  downloadEverythingBtn.classList.toggle("hidden", count < 2);
}

/* ---------- cookies modal ---------- */

function showCookiesModal() {
  cookiesModal.classList.remove("hidden");
  clearStatus(cookiesUploadStatus);
  cookiesFileInput.value = "";
}

function hideCookiesModal() {
  cookiesModal.classList.add("hidden");
  clearStatus(cookiesUploadStatus);
}

async function uploadCookiesFile() {
  const file = cookiesFileInput.files?.[0];
  if (!file) {
    setStatus(cookiesUploadStatus, "Choose a cookies.txt file first.", "error");
    return;
  }

  cookiesUploadBtn.disabled = true;
  setStatus(cookiesUploadStatus, "Validating cookies…", "loading");

  try {
    const formData = new FormData();
    formData.append("file", file, file.name);

    const res = await fetch("/api/youtube/cookies", {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(apiErrorMessage(data, "Cookies validation failed"));
    }

    setStatus(cookiesUploadStatus, data.message || "Cookies saved. Retry your download.", "success");
  } catch (err) {
    setStatus(cookiesUploadStatus, err.message, "error");
  } finally {
    cookiesUploadBtn.disabled = false;
  }
}

/* ---------- video cards ---------- */

function platformBadge(data) {
  let label = "YouTube";
  if (data.platform === "twitch") {
    label = data.is_clip ? "Twitch Clip" : "Twitch VOD";
  } else if (data.platform === "twitter") {
    label = "Twitter/X";
    if (data.playlist_count && data.playlist_count > 1 && data.playlist_index) {
      label = `Twitter/X ${data.playlist_index}/${data.playlist_count}`;
    }
  } else if (data.is_live) {
    label = "YouTube Live";
  } else if (data.live_status === "post_live") {
    label = "YouTube (ended live)";
  } else if (data.is_clip) {
    label = "YouTube Clip";
  }
  const liveClass = data.is_live || data.live_status === "post_live" ? " badge-live" : "";
  return `<span class="badge badge-${data.platform}${liveClass}">${label}</span>`;
}

function createSegmentRow(card, values = {}) {
  const data = card._videoData;
  const count = card.querySelectorAll(".segment-row").length + 1;
  const title = values.title || `${data.title.slice(0, 60)} - Clip ${count}`;

  const row = document.createElement("div");
  row.className = "segment-row";
  row.innerHTML = `
    <input type="text" class="seg-title" placeholder="Title" />
    <input type="text" class="seg-start" value="${values.start || ""}" placeholder="Start (e.g. 1:23)" />
    <input type="text" class="seg-end" value="${values.end || ""}" placeholder="End (e.g. 2:45)" />
    <select class="seg-format">
      <option value="mp4">.mp4</option>
      <option value="mov">.mov</option>
    </select>
    <button type="button" class="remove-btn" title="Remove segment">&times;</button>
  `;
  row.querySelector(".seg-title").value = title;

  row.querySelector(".remove-btn").addEventListener("click", () => {
    const list = row.parentElement;
    if (list.querySelectorAll(".segment-row").length > 1) {
      row.remove();
    }
  });

  return row;
}

function createVideoCard(data) {
  videoCount += 1;
  const card = document.createElement("article");
  card.className = "video-card";
  card.dataset.url = data.url;
  card._videoData = data;

  const startHint = data.start_seconds > 0
    ? `<span class="start-hint">Link starts at ${formatSeconds(data.start_seconds)}</span>`
    : "";
  const liveHint = data.is_live
    ? `<span class="start-hint">Live — set start/end to capture a segment from the DVR/live timeline</span>`
    : data.live_status === "post_live"
      ? `<span class="start-hint">Ended livestream — segments download via DASH fragments</span>`
      : "";

  card.innerHTML = `
    <div class="card-header">
      <img class="card-thumb" src="${escapeHtml(data.thumbnail || "")}" alt="" loading="lazy" />
      <div class="card-meta">
        <p class="card-title">${escapeHtml(data.title)}</p>
        <p class="card-sub">
          ${platformBadge(data)}
          <span class="card-duration">${data.duration_label}</span>
          ${startHint}
          ${liveHint}
        </p>
        <div class="card-actions">
          <button type="button" class="ghost toggle-preview-btn">Show Preview</button>
          <button type="button" class="ghost remove-video-btn">Remove</button>
        </div>
      </div>
    </div>
    <div class="embed-wrap hidden"></div>
    <div class="segments-block">
      <div class="segments-list"></div>
      <div class="row segments-actions">
        <button type="button" class="ghost add-segment-btn">+ Add Segment</button>
        <button type="button" class="primary compact download-btn">Download Clips</button>
      </div>
      <p class="status card-status hidden"></p>
      <div class="progress-list"></div>
    </div>
  `;

  const segmentsList = card.querySelector(".segments-list");
  const defaults = {};
  if (data.start_seconds > 0) {
    defaults.start = formatSeconds(data.start_seconds);
  }
  segmentsList.appendChild(createSegmentRow(card, defaults));

  const embedWrap = card.querySelector(".embed-wrap");
  const toggleBtn = card.querySelector(".toggle-preview-btn");
  toggleBtn.addEventListener("click", () => {
    const isHidden = embedWrap.classList.toggle("hidden");
    toggleBtn.textContent = isHidden ? "Show Preview" : "Hide Preview";
    if (!isHidden && !embedWrap.querySelector("iframe")) {
      const iframe = document.createElement("iframe");
      iframe.src = data.embed_url;
      iframe.allowFullscreen = true;
      iframe.setAttribute("frameborder", "0");
      iframe.setAttribute("scrolling", "no");
      iframe.setAttribute(
        "allow",
        "accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
      );
      embedWrap.appendChild(iframe);
    }
  });

  card.querySelector(".remove-video-btn").addEventListener("click", () => {
    card.remove();
    updateVideosCount();
  });

  card.querySelector(".add-segment-btn").addEventListener("click", () => {
    segmentsList.appendChild(createSegmentRow(card));
  });

  card.querySelector(".download-btn").addEventListener("click", () => {
    downloadCard(card);
  });

  return card;
}

/* ---------- loading ---------- */

async function fetchVideoInfo(url) {
  const res = await fetch("/api/vod/info", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  const data = await res.json();
  if (!res.ok) {
    const err = new Error(apiErrorMessage(data, "Failed to load video"));
    err.needsCookies = responseNeedsCookies(data);
    throw err;
  }
  return Array.isArray(data.videos) && data.videos.length > 0 ? data.videos : [data];
}

async function loadVideos() {
  const urls = parseUrls(urlInput.value);
  if (urls.length === 0) {
    setStatus(loadStatus, "Paste at least one YouTube, Twitch, or Twitter/X URL.", "error");
    return;
  }

  const existing = new Set(
    [...videoCards.querySelectorAll(".video-card")].map((c) => c.dataset.url)
  );

  loadBtn.disabled = true;
  setStatus(loadStatus, `Loading ${urls.length} video(s)…`, "loading");

  const results = await Promise.allSettled(urls.map(fetchVideoInfo));

  const failures = [];
  let loaded = 0;
  let needsCookies = false;
  const newCards = document.createDocumentFragment();

  results.forEach((result, i) => {
    if (result.status === "fulfilled") {
      for (const video of result.value) {
        if (existing.has(video.url)) continue;
        existing.add(video.url);
        newCards.appendChild(createVideoCard(video));
        loaded += 1;
      }
    } else {
      failures.push(`${urls[i]} — ${result.reason.message}`);
      if (result.reason.needsCookies) needsCookies = true;
    }
  });

  // Newest batch on top; preserve paste order within the batch.
  videoCards.prepend(newCards);
  updateVideosCount();
  loadBtn.disabled = false;

  if (failures.length === 0) {
    urlInput.value = "";
    setStatus(loadStatus, `Loaded ${loaded} video(s).`, "success");
    setTimeout(() => clearStatus(loadStatus), 3000);
  } else {
    setStatus(
      loadStatus,
      `Loaded ${loaded}, failed ${failures.length}: ${failures.join(" | ")}`,
      "error"
    );
    if (needsCookies) showCookiesModal();
  }
}

/* ---------- downloading ---------- */

function collectSegments(card) {
  return [...card.querySelectorAll(".segment-row")].map((row) => ({
    title: row.querySelector(".seg-title").value.trim() || "clip",
    start: row.querySelector(".seg-start").value.trim(),
    end: row.querySelector(".seg-end").value.trim(),
    format: row.querySelector(".seg-format").value,
  }));
}

function ensureProgressItems(card, segments) {
  const progressList = card.querySelector(".progress-list");
  progressList.innerHTML = "";
  segments.forEach((seg, index) => {
    const item = document.createElement("div");
    item.className = "progress-item";
    item.dataset.index = String(index);
    item.innerHTML = `
      <p class="progress-label">Waiting — ${escapeHtml(seg.title)}</p>
      <div class="progress-bar-wrap">
        <div class="progress-bar"></div>
      </div>
    `;
    progressList.appendChild(item);
  });
}

function updateProgressItem(card, index, { percent = 0, statusText = "", done = false, error = false }) {
  const item = card.querySelector(`.progress-item[data-index="${index}"]`);
  if (!item) return;

  item.classList.toggle("done", done);
  item.classList.toggle("error", error);
  item.querySelector(".progress-label").textContent = statusText;
  item.querySelector(".progress-bar").style.width = `${Math.min(100, Math.max(0, percent))}%`;
}

function setCardBusy(card, busy) {
  card.querySelectorAll(".segments-block input, .segments-block select, .segments-block button")
    .forEach((el) => { el.disabled = busy; });
  card.querySelector(".remove-video-btn").disabled = busy;
}

function downloadCard(card) {
  return new Promise((resolve) => {
    downloadCardInner(card, resolve);
  });
}

async function downloadCardInner(card, resolve) {
  const cardStatus = card.querySelector(".card-status");
  const segments = collectSegments(card);

  if (segments.some((s) => (s.start && !s.end) || (!s.start && s.end))) {
    setStatus(cardStatus, "Provide both start and end, or leave both empty for the full video.", "error");
    resolve();
    return;
  }

  if (card._videoData?.is_live && segments.some((s) => !s.start && !s.end)) {
    setStatus(
      cardStatus,
      "Live streams need start and end timestamps (capture window). A full live download has no end.",
      "error"
    );
    resolve();
    return;
  }

  setCardBusy(card, true);
  activeJobs += 1;
  ensureProgressItems(card, segments);
  setStatus(cardStatus, "Starting download…", "loading");

  const finish = (text, type) => {
    activeJobs -= 1;
    setCardBusy(card, false);
    setStatus(cardStatus, text, type);
    resolve();
  };

  try {
    const res = await fetch("/api/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: card.dataset.url, segments }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (responseNeedsCookies(data)) showCookiesModal();
      throw new Error(apiErrorMessage(data, "Failed to start download"));
    }

    const source = new EventSource(`/api/download/${data.job_id}/events`);

    source.onmessage = (event) => {
      const payload = JSON.parse(event.data);

      switch (payload.type) {
        case "segment_start":
          updateProgressItem(card, payload.index, {
            percent: 0,
            statusText: `Downloading ${payload.title}…`,
          });
          break;
        case "progress":
          updateProgressItem(card, payload.index, {
            percent: payload.percent,
            statusText: payload.status_text,
          });
          break;
        case "segment_done":
          updateProgressItem(card, payload.index, {
            percent: 100,
            statusText: `Saved to ${payload.file_path}`,
            done: true,
          });
          break;
        case "segment_error":
          updateProgressItem(card, payload.index, {
            percent: 100,
            statusText: payload.message,
            error: true,
          });
          if (payload.cookies_required) showCookiesModal();
          break;
        case "job_done":
          source.close();
          if (payload.error) {
            finish(`Finished with errors: ${payload.error}`, "error");
          } else {
            finish(`Done — ${payload.completed?.length || 0} file(s) saved to Downloads.`, "success");
          }
          break;
        default:
          break;
      }
    };

    source.onerror = () => {
      source.close();
      finish("Lost connection to download progress.", "error");
    };
  } catch (err) {
    finish(err.message, "error");
  }
}

async function downloadEverything() {
  const cards = [...videoCards.querySelectorAll(".video-card")].filter(
    (card) => !card.querySelector(".download-btn").disabled
  );

  // Run at most two video jobs at a time so a big bulk batch doesn't
  // saturate the connection and slow everything down.
  const queue = [...cards];
  const workers = Array.from({ length: Math.min(2, queue.length) }, async () => {
    while (queue.length > 0) {
      const card = queue.shift();
      await downloadCard(card);
    }
  });
  await Promise.all(workers);
}

/* ---------- transcribing ---------- */

let transcribeBusy = false;
let transcriptData = null;

function setTranscribeBusy(busy) {
  transcribeBusy = busy;
  transcribeBtn.disabled = busy;
  transcribeDropzone.classList.toggle("busy", busy);
}

function updateTranscribeProgress({ percent = 0, status_text: statusText = "" }) {
  transcribeProgress.classList.remove("hidden");
  transcribeProgressLabel.textContent = statusText;
  transcribeProgressBar.style.width = `${Math.min(100, Math.max(0, percent))}%`;
}

function showTranscribeResults({ transcript, transcript_timestamped, filename_base, elapsed_seconds }) {
  transcriptData = {
    transcript,
    timestamped: transcript_timestamped,
    filenameBase: filename_base || "transcript",
  };
  transcribeResultsTitle.textContent = `Transcript ready — ${transcriptData.filenameBase} (${elapsed_seconds ?? "?"}s)`;
  transcribeResults.classList.remove("hidden");
}

async function copyToClipboard(text, label) {
  try {
    await navigator.clipboard.writeText(text);
    setStatus(transcribeStatus, `${label} copied to clipboard.`, "success");
  } catch {
    setStatus(transcribeStatus, "Could not access the clipboard.", "error");
  }
  setTimeout(() => clearStatus(transcribeStatus), 3000);
}

function downloadTextFile(text, filename) {
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function startTranscribe(file) {
  if (!file || transcribeBusy) return;

  setTranscribeBusy(true);
  transcribeResults.classList.add("hidden");
  transcriptData = null;
  clearStatus(transcribeStatus);
  updateTranscribeProgress({ percent: 0, status_text: `Uploading ${file.name}…` });

  const finish = (message, type) => {
    setTranscribeBusy(false);
    if (message) setStatus(transcribeStatus, message, type);
    if (type === "error") transcribeProgress.classList.add("hidden");
  };

  try {
    const formData = new FormData();
    formData.append("file", file, file.name);

    const res = await fetch("/api/transcribe", { method: "POST", body: formData });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(apiErrorMessage(data, "Transcription failed to start"));
    }

    const source = new EventSource(`/api/transcribe/${data.job_id}/events`);
    source.onmessage = (event) => {
      const payload = JSON.parse(event.data);
      switch (payload.type) {
        case "progress":
          updateTranscribeProgress(payload);
          break;
        case "job_done":
          source.close();
          updateTranscribeProgress({ percent: 100, status_text: "Done" });
          showTranscribeResults(payload);
          finish("", "success");
          break;
        case "job_error":
          source.close();
          finish(payload.message || "Transcription failed.", "error");
          break;
        default:
          break;
      }
    };
    source.onerror = () => {
      source.close();
      finish("Lost connection to transcription progress.", "error");
    };
  } catch (err) {
    finish(err.message, "error");
  }
}

transcribeBtn.addEventListener("click", () => {
  if (transcribeBusy) return;
  transcribeDropzone.classList.remove("hidden");
  transcribeFileInput.click();
});

transcribeDropzone.addEventListener("click", () => {
  if (!transcribeBusy) transcribeFileInput.click();
});

transcribeFileInput.addEventListener("change", () => {
  const file = transcribeFileInput.files?.[0];
  transcribeFileInput.value = "";
  if (file) startTranscribe(file);
});

["dragenter", "dragover"].forEach((name) => {
  transcribeDropzone.addEventListener(name, (e) => {
    e.preventDefault();
    if (!transcribeBusy) transcribeDropzone.classList.add("dragover");
  });
});
["dragleave", "drop"].forEach((name) => {
  transcribeDropzone.addEventListener(name, (e) => {
    e.preventDefault();
    transcribeDropzone.classList.remove("dragover");
  });
});
transcribeDropzone.addEventListener("drop", (e) => {
  const file = e.dataTransfer?.files?.[0];
  if (file) startTranscribe(file);
});

document.getElementById("copy-transcript-btn").addEventListener("click", () => {
  if (transcriptData) copyToClipboard(transcriptData.transcript, "Transcript");
});
document.getElementById("copy-timestamped-btn").addEventListener("click", () => {
  if (transcriptData) copyToClipboard(transcriptData.timestamped, "Timestamped transcript");
});
document.getElementById("download-transcript-btn").addEventListener("click", () => {
  if (transcriptData) {
    downloadTextFile(transcriptData.transcript, `${transcriptData.filenameBase}.transcript.txt`);
  }
});
document.getElementById("download-timestamped-btn").addEventListener("click", () => {
  if (transcriptData) {
    downloadTextFile(transcriptData.timestamped, `${transcriptData.filenameBase}.timestamped.txt`);
  }
});

/* ---------- wiring ---------- */

loadBtn.addEventListener("click", loadVideos);
urlInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
    e.preventDefault();
    loadVideos();
  }
});
clearBtn.addEventListener("click", () => {
  if (activeJobs > 0) return;
  urlInput.value = "";
  videoCards.innerHTML = "";
  clearStatus(loadStatus);
  updateVideosCount();
});
downloadEverythingBtn.addEventListener("click", downloadEverything);
cookiesUploadBtn.addEventListener("click", uploadCookiesFile);
cookiesModalClose.addEventListener("click", hideCookiesModal);
cookiesModal.querySelectorAll("[data-close-cookies-modal]").forEach((el) => {
  el.addEventListener("click", hideCookiesModal);
});
