const form = document.querySelector("#analysis-form");
const fileInput = document.querySelector("#resume");
const fileName = document.querySelector("#file-name");
const analyzeButton = document.querySelector("#analyze-button");
const emptyState = document.querySelector("#empty-state");
const loadingState = document.querySelector("#loading-state");
const results = document.querySelector("#results");

fileInput.addEventListener("change", () => {
  fileName.textContent = fileInput.files[0]?.name || "PDF or DOCX, under 8 MB";
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(form);
  analyzeButton.disabled = true;
  emptyState.classList.add("hidden");
  results.classList.add("hidden");
  loadingState.classList.remove("hidden");

  try {
    const response = await fetch("/api/analyze", {
      method: "POST",
      body: data,
    });
    const payload = await response.json();
    if (!response.ok || payload.error) {
      throw new Error(payload.error || "Could not analyze this resume.");
    }
    renderResults(payload);
  } catch (error) {
    results.innerHTML = `<div class="section error"><h3>Analysis failed</h3><p>${escapeHtml(error.message)}</p></div>`;
    results.classList.remove("hidden");
  } finally {
    loadingState.classList.add("hidden");
    analyzeButton.disabled = false;
  }
});

function renderResults(data) {
  const structured = data.structured;
  const ats = data.ats;
  const match = data.job_match;
  const review = data.recruiter_review;

  results.innerHTML = `
    <div class="score-grid">
      ${scoreCard("Final Score", `${review.final_score}/100`)}
      ${scoreCard("ATS Score", `${ats.score}/100`)}
      ${scoreCard("Role Fit", `${match.fit_percentage}%`)}
    </div>

    ${section("Matched Skills", chips(match.matched_skills, "chip"))}
    ${section("Missing Skills", chips(match.missing_skills, "chip missing"))}
    ${section("Parser Agent Output", parserOutput(structured))}
    ${section("ATS Agent", listBlock("Wins", ats.wins) + listBlock("Issues", ats.issues))}
    ${section("Recruiter Review", reviewBlock(review))}
    ${section("Bullet Point Improver", rewriteBlock(data.rewrites))}
    ${section("Personalized Roadmap", list(data.roadmap))}
    ${section("Extracted Text Preview", `<pre class="preview">${escapeHtml(data.text_preview)}</pre>`)}
  `;
  results.classList.remove("hidden");
}

function scoreCard(label, value) {
  return `<article class="score-card"><span>${label}</span><strong>${value}</strong></article>`;
}

function section(title, body) {
  return `<article class="section"><h3>${title}</h3>${body}</article>`;
}

function chips(items, className) {
  if (!items || items.length === 0) return `<p class="drop-hint">Nothing detected yet.</p>`;
  return `<div class="chips">${items.map((item) => `<span class="${className}">${escapeHtml(item)}</span>`).join("")}</div>`;
}

function list(items) {
  if (!items || items.length === 0) return `<p class="drop-hint">No items found.</p>`;
  return `<ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;
}

function listBlock(title, items) {
  return `<h4>${title}</h4>${list(items)}`;
}

function parserOutput(data) {
  return `
    <div class="chips">
      <span class="chip">${data.word_count} words</span>
      <span class="chip">${data.line_count} lines</span>
      <span class="chip">Email: ${escapeHtml(data.contact.email)}</span>
      <span class="chip">Phone: ${escapeHtml(data.contact.phone)}</span>
    </div>
    <h4>Headings found</h4>
    ${chips(data.headings_found, "chip")}
    <h4>Detected skills</h4>
    ${chips(data.skills, "chip")}
  `;
}

function reviewBlock(review) {
  return `
    ${listBlock("What is strong", review.strong)}
    ${listBlock("What is weak", review.weak)}
    ${listBlock("What to remove", review.remove)}
    ${listBlock("What to add", review.add)}
  `;
}

function rewriteBlock(rewrites) {
  if (!rewrites || rewrites.length === 0) {
    return `<p class="drop-hint">No weak bullets detected from the extracted text. Add clear bullet points if this seems empty.</p>`;
  }
  return rewrites.map((item) => `
    <div class="rewrite">
      <div class="before"><strong>Before:</strong> ${escapeHtml(item.before)}</div>
      <div class="after"><strong>After:</strong> ${escapeHtml(item.after)}</div>
    </div>
  `).join("");
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}
