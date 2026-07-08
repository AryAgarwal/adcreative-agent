const POLL_INTERVAL_MS = 1500;

function statusLabel(status) {
  return { pending: "pending", running: "running", completed: "done", failed: "error" }[status] || status;
}

function renderLog(data) {
  const list = document.getElementById("activity-list");
  list.innerHTML = "";
  for (const a of data.activities) {
    const li = document.createElement("li");
    li.className = `status-${a.status}`;
    const dot = document.createElement("span");
    dot.className = "status-dot";
    const name = document.createElement("span");
    name.textContent = a.name;
    li.appendChild(dot);
    li.appendChild(name);
    if (a.retries > 0) {
      const retryBadge = document.createElement("span");
      retryBadge.className = "retry-badge";
      retryBadge.textContent = `failed x${a.retries}`;
      li.appendChild(retryBadge);
    }
    const label = document.createElement("span");
    label.className = "status-label";
    label.textContent = statusLabel(a.status);
    li.appendChild(label);
    list.appendChild(li);
  }

  const raw = document.getElementById("raw-log");
  raw.textContent = data.entries
    .map((e) => `${new Date(e.timestamp * 1000).toLocaleTimeString()}  ${e.activity.padEnd(26)} ${e.status}`)
    .join("\n");
}

function shotCard(shot) {
  const img = shot.image_path
    ? `<img src="/api/image/${shot.image_path}" alt="${shot.shot_type}" loading="lazy" />`
    : `<div style="height:100px;display:flex;align-items:center;justify-content:center;color:#999;font-size:0.7rem;">no image</div>`;
  return `
    <div class="shot-card">
      ${img}
      <div class="shot-body">
        <div class="shot-type">${shot.shot_type}</div>
        <div class="shot-text">${shot.on_screen_text || ""}</div>
        <div class="shot-vo">${shot.voiceover_line || ""}</div>
      </div>
    </div>`;
}

function storyboardCard(scored, isWinner) {
  const sb = scored.storyboard;
  const shots = sb.shots.map(shotCard).join("");
  const breakdown = scored.breakdown
    .map(
      (b) => `<div class="breakdown-item">${b.rationale}</div>`
    )
    .join("");
  return `
    <div class="storyboard-card ${isWinner ? "winner" : ""}">
      <h3>${sb.hook_angle} ${isWinner ? '<span class="badge-winner">WINNER</span>' : ""}</h3>
      <p class="score">Total score: ${scored.total_score}</p>
      <div class="filmstrip">${shots}</div>
      <details class="breakdown">
        <summary>Score breakdown &amp; rationale</summary>
        ${breakdown}
      </details>
    </div>`;
}

function renderResult(data) {
  const empty = document.getElementById("result-empty");
  const content = document.getElementById("result-content");
  if (!data.ready) {
    empty.hidden = false;
    content.hidden = true;
    return;
  }
  empty.hidden = true;
  content.hidden = false;

  const r = data.result;
  const caveat = `<p class="hint">${r.rubric_caveat}</p>`;
  const winnerCard = storyboardCard(r.winner, true);
  const runnersUp = r.runners_up.map((s) => storyboardCard(s, false)).join("");
  content.innerHTML = caveat + winnerCard + runnersUp;
}

async function poll() {
  try {
    const [logRes, resultRes] = await Promise.all([
      fetch("/api/log").then((r) => r.json()),
      fetch("/api/result").then((r) => r.json()),
    ]);
    renderLog(logRes);
    renderResult(resultRes);
  } catch (e) {
    console.error("poll failed", e);
  }
}

poll();
setInterval(poll, POLL_INTERVAL_MS);
