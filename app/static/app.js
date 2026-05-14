const form = document.getElementById("question-form");
const learningAreaInput = document.getElementById("learning-area");
const countInput = document.getElementById("count");
const difficultyInput = document.getElementById("difficulty");
const submitButton = document.getElementById("submit-button");
const statusElement = document.getElementById("status");
const questionsLoadingElement = document.getElementById("questions-loading");
const errorElement = document.getElementById("error");
const resultsElement = document.getElementById("results");
const resultCountElement = document.getElementById("result-count");
const downloadPdfButton = document.getElementById("download-pdf-button");
const submitAnswersButton = document.getElementById("submit-answers-button");
const metricsToggleButton = document.getElementById("metrics-toggle-button");
const metricsRefreshButton = document.getElementById("metrics-refresh-button");
const metricsPanel = document.getElementById("metrics-panel");
const metricsStatusElement = document.getElementById("metrics-status");
const metricsSummaryElement = document.getElementById("metrics-summary");
const metricsDetailsElement = document.getElementById("metrics-details");
const submissionStatusElement = document.getElementById("submission-status");
const submissionSummaryElement = document.getElementById("submission-summary");
const filterButtons = Array.from(document.querySelectorAll(".toggle-button"));

let allQuestions = [];
let activeDifficultyFilter = "all";
let selectedAnswers = {};
let gradingResultsByQuestionId = {};
let isSubmittingAnswers = false;
let hasSubmittedAnswers = false;
let isMetricsVisible = false;
let isFetchingMetrics = false;
let hasFetchedMetrics = false;
let cachedMetricsPayload = null;
const MIN_LOADING_VISIBILITY_MS = 250;
let lastRequest = {
    learningArea: "general",
    count: 5,
    difficulty: "any"
};

function waitForNextPaint() {
    return new Promise((resolve) => {
        window.requestAnimationFrame(() => resolve());
    });
}

function escapeHtml(value) {
    return value
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
}

function getFilteredQuestions() {
    if (activeDifficultyFilter === "all") {
        return allQuestions;
    }

    return allQuestions.filter((item) => item.difficulty === activeDifficultyFilter);
}

function updateDownloadButtonState() {
    if (!downloadPdfButton) {
        return;
    }

    downloadPdfButton.disabled = getFilteredQuestions().length === 0;
}

function updateSubmitAnswersButtonState() {
    if (!submitAnswersButton) {
        return;
    }

    const totalQuestions = allQuestions.length;
    const answeredCount = allQuestions.filter((item) => Boolean(selectedAnswers[item.question_id])).length;
    const isReadyToSubmit = totalQuestions > 0 && answeredCount === totalQuestions;

    submitAnswersButton.disabled = !isReadyToSubmit || isSubmittingAnswers || hasSubmittedAnswers;
    if (hasSubmittedAnswers) {
        submitAnswersButton.textContent = "Answers submitted";
        return;
    }

    submitAnswersButton.textContent = totalQuestions
        ? `Submit answers (${answeredCount}/${totalQuestions})`
        : "Submit answers";
}

function renderOptions(options, questionId) {
    if (!Array.isArray(options) || options.length !== 4) {
        return "";
    }

    const labels = ["A", "B", "C", "D"];
    const safeQuestionId = escapeHtml(questionId || "unknown");

    return `<ol class="answer-options">${options
        .map((optionText, index) => {
            const optionLabel = labels[index] || "?";
            const optionId = `option-${safeQuestionId}-${optionLabel}`;
            const isChecked = selectedAnswers[questionId] === optionLabel ? "checked" : "";
            return `<li class="answer-option">
                        <input id="${optionId}" type="radio" name="answer-${safeQuestionId}" value="${optionLabel}" data-question-id="${safeQuestionId}" ${isChecked} />
                        <label for="${optionId}"><span class="option-key">${optionLabel}.</span> ${escapeHtml(String(optionText))}</label>
                    </li>`;
        })
        .join("")}</ol>`;
}

function renderGradingResult(questionId) {
    const result = gradingResultsByQuestionId[questionId];
    if (!result) {
        return "";
    }

    const cardClass = result.is_correct ? "is-correct" : "is-incorrect";
    const label = result.is_correct ? "Correct" : "Incorrect";
    const solutionSteps = Array.isArray(result.solution_steps)
        ? result.solution_steps.map((step) => `<li>${escapeHtml(String(step))}</li>`).join("")
        : "";

    return `<section class="grading-result ${cardClass}">
                <p class="grading-label">${label}</p>
                <p class="grading-detail">Your answer: <strong>${escapeHtml(result.selected_option_key)}</strong> | Correct answer: <strong>${escapeHtml(result.correct_option_key)}</strong></p>
                <ol class="solution-steps">${solutionSteps}</ol>
            </section>`;
}

function renderQuestions() {
    const questions = getFilteredQuestions();

    if (!questions.length) {
        resultsElement.innerHTML = "";
        resultCountElement.textContent = allQuestions.length
            ? `0 questions for ${activeDifficultyFilter}`
            : "0 questions";
        updateDownloadButtonState();
        return;
    }

    resultsElement.innerHTML = questions
        .map(
            (item) => {
                return `
                <li>
                    <article class="question-card">
                        <p class="question-text">${escapeHtml(item.question)}</p>
                        <span class="question-meta">Difficulty: ${escapeHtml(item.difficulty)}</span>
                        ${renderOptions(item.options, item.question_id)}
                        ${renderGradingResult(item.question_id)}
                    </article>
                </li>
            `;
            }
        )
        .join("");

    const suffix = activeDifficultyFilter === "all" ? "" : ` (${activeDifficultyFilter})`;
    resultCountElement.textContent = `${questions.length} question${questions.length === 1 ? "" : "s"}${suffix}`;
    updateDownloadButtonState();
    updateSubmitAnswersButtonState();
}

function updateToggleButtons() {
    filterButtons.forEach((button) => {
        const isActive = button.dataset.filter === activeDifficultyFilter;
        button.classList.toggle("is-active", isActive);
        button.setAttribute("aria-pressed", String(isActive));
    });
}

function handleFilterClick(event) {
    const nextFilter = event.currentTarget.dataset.filter;
    activeDifficultyFilter = nextFilter || "all";
    updateToggleButtons();
    renderQuestions();
}

function toKebabCase(value) {
    return value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

function downloadQuestionsPdf() {
    errorElement.textContent = "";

    const filteredQuestions = getFilteredQuestions();
    if (!filteredQuestions.length) {
        statusElement.textContent = "No questions available to export.";
        updateDownloadButtonState();
        return;
    }

    if (!window.jspdf || !window.jspdf.jsPDF) {
        errorElement.textContent = "PDF library is not available. Refresh the page and try again.";
        return;
    }

    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ unit: "pt", format: "a4" });
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    const marginX = 48;
    const marginY = 52;
    const contentWidth = pageWidth - (marginX * 2);
    const lineHeight = 18;
    let y = marginY;

    function ensureSpace(heightNeeded) {
        if (y + heightNeeded > pageHeight - marginY) {
            doc.addPage();
            y = marginY;
        }
    }

    function writeLine(text, fontSize = 11, isBold = false) {
        doc.setFont("helvetica", isBold ? "bold" : "normal");
        doc.setFontSize(fontSize);
        ensureSpace(lineHeight);
        doc.text(text, marginX, y);
        y += lineHeight;
    }

    writeLine("Hogwarts Edition: Year 8 Maths Question Set", 16, true);
    y += 2;

    writeLine(`Generated: ${new Date().toLocaleString()}`);
    writeLine(`Learning area: ${lastRequest.learningArea}`);
    writeLine(`Requested count: ${lastRequest.count}`);
    writeLine(`Requested difficulty: ${lastRequest.difficulty}`);
    writeLine(`Visible filter: ${activeDifficultyFilter}`);
    y += 6;

    filteredQuestions.forEach((item, index) => {
        const heading = `Q${index + 1} (${item.difficulty})`;
        writeLine(heading, 12, true);

        const wrappedLines = doc.splitTextToSize(item.question, contentWidth);
        wrappedLines.forEach((line) => {
            writeLine(line, 11, false);
        });

        if (Array.isArray(item.options)) {
            ["A", "B", "C", "D"].forEach((label, optionIndex) => {
                const optionText = item.options[optionIndex];
                if (typeof optionText === "string") {
                    writeLine(`${label}. ${optionText}`, 11, false);
                }
            });
        }

        y += 8;
    });

    const fileDate = new Date().toISOString().slice(0, 10);
    const areaPart = toKebabCase(lastRequest.learningArea) || "general";
    const filterPart = toKebabCase(activeDifficultyFilter) || "all";
    const filename = `maths-questions-${areaPart}-${filterPart}-${fileDate}.pdf`;

    doc.save(filename);
    statusElement.textContent = `Downloaded PDF: ${filename}`;
}

function renderSubmissionSummary(payload) {
    const summary = payload?.summary;
    if (!summary) {
        submissionSummaryElement.innerHTML = "";
        return;
    }

    submissionSummaryElement.innerHTML = `<p><strong>Score:</strong> ${summary.correct}/${summary.total} (${summary.score_percent}%)</p>`;
}

function setQuestionsLoading(isLoading) {
    if (!questionsLoadingElement) {
        return;
    }

    questionsLoadingElement.hidden = !isLoading;
}

function updateMetricsButtons() {
    if (metricsToggleButton) {
        metricsToggleButton.textContent = isMetricsVisible ? "Hide metrics" : "Show metrics";
    }

    if (metricsRefreshButton) {
        metricsRefreshButton.disabled = !isMetricsVisible || isFetchingMetrics;
    }
}

function setMetricsVisible(nextVisible) {
    isMetricsVisible = nextVisible;
    if (metricsPanel) {
        metricsPanel.hidden = !isMetricsVisible;
    }
    updateMetricsButtons();
}

function renderMetrics(payload) {
    const summary = payload?.summary;
    const details = payload?.details_by_learning_area;
    if (!summary || typeof summary !== "object") {
        metricsSummaryElement.innerHTML = "";
        metricsDetailsElement.innerHTML = "";
        return;
    }

    const totalAnswered = Number(summary.total_questions_answered ?? 0);
    const successRate = Number(summary.success_rate ?? 0);
    const difficultyOrder = ["easy", "medium", "hard"];
    const difficultyBars = difficultyOrder
        .map((difficulty) => {
            const attempts = Object.values(details || {}).reduce(
                (acc, areaStats) => acc + Number(areaStats?.[difficulty]?.attempts || 0),
                0
            );
            const correct = Object.values(details || {}).reduce(
                (acc, areaStats) => acc + Number(areaStats?.[difficulty]?.correct || 0),
                0
            );
            const rate = attempts ? Number(((correct / attempts) * 100).toFixed(2)) : 0;
            return `<div class="metrics-bar-row">
                        <span class="metrics-bar-label">${escapeHtml(difficulty)}</span>
                        <div class="metrics-bar-track"><span class="metrics-bar-fill" style="width: ${Math.min(Math.max(rate, 0), 100)}%"></span></div>
                        <span class="metrics-bar-value">${rate}%</span>
                    </div>`;
        })
        .join("");

    metricsSummaryElement.innerHTML = `
        <h4>Summary</h4>
        <p><strong>Total questions answered:</strong> ${totalAnswered}</p>
        <div class="metrics-bar-chart">
            <div class="metrics-bar-row">
                <span class="metrics-bar-label">overall</span>
                <div class="metrics-bar-track"><span class="metrics-bar-fill" style="width: ${Math.min(Math.max(successRate, 0), 100)}%"></span></div>
                <span class="metrics-bar-value">${successRate}%</span>
            </div>
            ${difficultyBars}
        </div>
    `;

    if (!totalAnswered) {
        metricsDetailsElement.innerHTML = `<h4>Details</h4><p>No answers submitted yet</p>`;
        return;
    }

    const learningAreas = Object.keys(details || {}).sort((a, b) => a.localeCompare(b));
    const tableRows = learningAreas
        .map((learningArea) => {
            const difficultyStats = details[learningArea] || {};
            return difficultyOrder
                .map((difficulty) => {
                    const stats = difficultyStats[difficulty] || { attempts: 0, correct: 0, success_rate: 0 };
                    return `<tr>
                                <td>${escapeHtml(learningArea)}</td>
                                <td>${escapeHtml(difficulty)}</td>
                                <td>${stats.attempts}</td>
                                <td>${stats.correct}</td>
                                <td>${stats.success_rate}%</td>
                            </tr>`;
                })
                .join("");
        })
        .join("");

    metricsDetailsElement.innerHTML = `
        <h4>Details</h4>
        <div class="metrics-table-wrapper">
            <table class="metrics-table">
                <thead>
                    <tr>
                        <th>Learning Area</th>
                        <th>Difficulty</th>
                        <th>Attempts</th>
                        <th>Correct</th>
                        <th>Success Rate</th>
                    </tr>
                </thead>
                <tbody>${tableRows}</tbody>
            </table>
        </div>
    `;
}

async function fetchMetrics(forceRefresh = false) {
    if (hasFetchedMetrics && cachedMetricsPayload && !forceRefresh) {
        return cachedMetricsPayload;
    }

    isFetchingMetrics = true;
    updateMetricsButtons();
    if (metricsStatusElement) {
        metricsStatusElement.textContent = "Loading metrics...";
    }

    try {
        const response = await fetch("/stats/success-rate");
        const payload = await response.json();
        if (!response.ok) {
            throw new Error(payload?.detail || "Unable to load metrics.");
        }

        cachedMetricsPayload = payload;
        hasFetchedMetrics = true;
        if (metricsStatusElement) {
            metricsStatusElement.textContent = "";
        }
        return payload;
    } finally {
        isFetchingMetrics = false;
        updateMetricsButtons();
    }
}

async function toggleMetrics() {
    const nextVisible = !isMetricsVisible;
    setMetricsVisible(nextVisible);

    if (!nextVisible) {
        return;
    }

    try {
        const payload = await fetchMetrics(false);
        renderMetrics(payload);
    } catch (error) {
        metricsStatusElement.textContent = error instanceof Error ? error.message : String(error);
    }
}

async function refreshMetrics() {
    if (!isMetricsVisible) {
        return;
    }

    try {
        const payload = await fetchMetrics(true);
        renderMetrics(payload);
    } catch (error) {
        metricsStatusElement.textContent = error instanceof Error ? error.message : String(error);
    }
}

async function submitAnswers() {
    errorElement.textContent = "";
    submissionStatusElement.textContent = "";

    if (!allQuestions.length) {
        errorElement.textContent = "Generate questions first.";
        return;
    }

    if (hasSubmittedAnswers) {
        return;
    }

    const unanswered = allQuestions.filter((item) => !selectedAnswers[item.question_id]);
    if (unanswered.length) {
        errorElement.textContent = `Please answer all questions before submitting. Missing: ${unanswered.length}.`;
        return;
    }

    const answers = allQuestions.map((item) => ({
        question_id: item.question_id,
        selected_option_key: selectedAnswers[item.question_id]
    }));

    isSubmittingAnswers = true;
    updateSubmitAnswersButtonState();
    submissionStatusElement.textContent = "Submitting answers...";

    try {
        const response = await fetch("/answers", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ answers })
        });
        const payload = await response.json();

        if (!response.ok) {
            const detail = payload?.detail ?? "Unable to submit answers.";
            errorElement.textContent = typeof detail === "string" ? detail : JSON.stringify(detail, null, 2);
            submissionStatusElement.textContent = "";
            return;
        }

        gradingResultsByQuestionId = {};
        (payload.results || []).forEach((resultItem) => {
            gradingResultsByQuestionId[resultItem.question_id] = resultItem;
        });

        hasSubmittedAnswers = true;
        renderQuestions();
        renderSubmissionSummary(payload);
        setMetricsVisible(false);
        submissionStatusElement.textContent = "Answers submitted and validated.";
    } catch (error) {
        errorElement.textContent = error instanceof Error ? error.message : String(error);
        submissionStatusElement.textContent = "";
    } finally {
        isSubmittingAnswers = false;
        updateSubmitAnswersButtonState();
    }
}

async function fetchQuestions(event) {
    event.preventDefault();

    const params = new URLSearchParams();
    const learningArea = learningAreaInput.value.trim();
    const rawCount = Number.parseInt(countInput.value, 10);
    const safeCount = Number.isNaN(rawCount) ? 5 : Math.min(Math.max(rawCount, 1), 10);
    const difficulty = difficultyInput.value.trim();

    if (learningArea) {
        params.set("learning_area", learningArea);
    }
    params.set("count", String(safeCount));
    if (difficulty) {
        params.set("difficulty", difficulty);
    }

    lastRequest = {
        learningArea: learningArea || "general",
        count: safeCount,
        difficulty: difficulty || "any"
    };

    submitButton.disabled = true;
    statusElement.textContent = "Generating questions...";
    setQuestionsLoading(true);
    const loadingStartedAt = (window.performance && typeof window.performance.now === "function")
        ? window.performance.now()
        : Date.now();
    errorElement.textContent = "";
    allQuestions = [];
    selectedAnswers = {};
    gradingResultsByQuestionId = {};
    hasSubmittedAnswers = false;
    resultsElement.innerHTML = "";
    resultCountElement.textContent = "";
    submissionStatusElement.textContent = "";
    submissionSummaryElement.innerHTML = "";
    activeDifficultyFilter = "all";
    updateToggleButtons();
    updateDownloadButtonState();
    updateSubmitAnswersButtonState();

    try {
        // Let the browser render the loading indicator before network work begins.
        await waitForNextPaint();
        const response = await fetch(`/questions?${params.toString()}`);
        const payload = await response.json();

        if (!response.ok) {
            const detail = payload?.detail ?? "Unable to generate questions.";
            errorElement.textContent = typeof detail === "string" ? detail : JSON.stringify(detail, null, 2);
            statusElement.textContent = "";
            return;
        }

        allQuestions = Array.isArray(payload) ? payload : [];
        renderQuestions();
        statusElement.textContent = "Questions generated successfully.";
    } catch (error) {
        errorElement.textContent = error instanceof Error ? error.message : String(error);
        statusElement.textContent = "";
    } finally {
        submitButton.disabled = false;
        const now = (window.performance && typeof window.performance.now === "function")
            ? window.performance.now()
            : Date.now();
        const elapsed = now - loadingStartedAt;
        if (elapsed < MIN_LOADING_VISIBILITY_MS) {
            await new Promise((resolve) => {
                window.setTimeout(resolve, MIN_LOADING_VISIBILITY_MS - elapsed);
            });
        }
        setQuestionsLoading(false);
        countInput.value = String(safeCount);
    }
}

form.addEventListener("submit", fetchQuestions);
resultsElement.addEventListener("change", (event) => {
    const target = event.target;
    if (!(target instanceof HTMLInputElement) || target.type !== "radio") {
        return;
    }

    const questionId = target.dataset.questionId;
    if (!questionId) {
        return;
    }

    selectedAnswers[questionId] = target.value;
    updateSubmitAnswersButtonState();
    if (gradingResultsByQuestionId[questionId]) {
        delete gradingResultsByQuestionId[questionId];
        renderQuestions();
    }
});
filterButtons.forEach((button) => button.addEventListener("click", handleFilterClick));
if (downloadPdfButton) {
    downloadPdfButton.addEventListener("click", downloadQuestionsPdf);
}
if (submitAnswersButton) {
    submitAnswersButton.addEventListener("click", submitAnswers);
}
if (metricsToggleButton) {
    metricsToggleButton.addEventListener("click", toggleMetrics);
}
if (metricsRefreshButton) {
    metricsRefreshButton.addEventListener("click", refreshMetrics);
}
updateToggleButtons();
updateDownloadButtonState();
updateSubmitAnswersButtonState();
setMetricsVisible(false);

