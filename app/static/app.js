const form = document.getElementById("question-form");
const learningAreaInput = document.getElementById("learning-area");
const countInput = document.getElementById("count");
const difficultyInput = document.getElementById("difficulty");
const submitButton = document.getElementById("submit-button");
const statusElement = document.getElementById("status");
const errorElement = document.getElementById("error");
const resultsElement = document.getElementById("results");
const resultCountElement = document.getElementById("result-count");
const downloadPdfButton = document.getElementById("download-pdf-button");
const filterButtons = Array.from(document.querySelectorAll(".toggle-button"));

let allQuestions = [];
let activeDifficultyFilter = "all";
let lastRequest = {
    learningArea: "general",
    count: 5,
    difficulty: "any"
};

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

function renderSolutionSteps(solutionSteps) {
    if (!Array.isArray(solutionSteps) || !solutionSteps.length) {
        return "";
    }

    return `<ol class="solution-steps">${solutionSteps
        .map((step) => `<li>${escapeHtml(step)}</li>`)
        .join("")}</ol>`;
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
            (item, index) => {
                const hasSolutionSteps = Array.isArray(item.solution_steps) && item.solution_steps.length;
                const detailsId = `solution-steps-${index}`;

                return `
                <li>
                    <article class="question-card">
                        <p class="question-text">${escapeHtml(item.question)}</p>
                        <span class="question-meta">Difficulty: ${escapeHtml(item.difficulty)}</span>
                        ${hasSolutionSteps
                            ? `<div class="question-solutions">
                                    <button
                                        type="button"
                                        class="solution-toggle-button"
                                        data-question-index="${index}"
                                        aria-expanded="false"
                                        aria-controls="${detailsId}"
                                    >
                                        Show solution steps
                                    </button>
                                    <div id="${detailsId}" class="solution-steps-container" hidden></div>
                                </div>`
                            : ""
                        }
                    </article>
                </li>
            `;
            }
        )
        .join("");

    const suffix = activeDifficultyFilter === "all" ? "" : ` (${activeDifficultyFilter})`;
    resultCountElement.textContent = `${questions.length} question${questions.length === 1 ? "" : "s"}${suffix}`;
    updateDownloadButtonState();
}

function toggleSolutionSteps(toggleButton) {
    const questionIndex = Number.parseInt(toggleButton.dataset.questionIndex || "", 10);
    if (Number.isNaN(questionIndex)) {
        return;
    }

    const detailsId = toggleButton.getAttribute("aria-controls");
    if (!detailsId) {
        return;
    }

    const detailsElement = document.getElementById(detailsId);
    if (!detailsElement) {
        return;
    }

    const isExpanded = toggleButton.getAttribute("aria-expanded") === "true";
    if (isExpanded) {
        toggleButton.setAttribute("aria-expanded", "false");
        toggleButton.textContent = "Show solution steps";
        detailsElement.hidden = true;
        return;
    }

    if (!detailsElement.innerHTML.trim()) {
        const questions = getFilteredQuestions();
        const selectedQuestion = questions[questionIndex];
        detailsElement.innerHTML = renderSolutionSteps(selectedQuestion?.solution_steps);
    }

    toggleButton.setAttribute("aria-expanded", "true");
    toggleButton.textContent = "Hide solution steps";
    detailsElement.hidden = false;
}

function handleSolutionToggleClick(event) {
    const toggleButton = event.target.closest(".solution-toggle-button");
    if (!toggleButton || !resultsElement.contains(toggleButton)) {
        return;
    }

    toggleSolutionSteps(toggleButton);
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

        y += 8;
    });

    const fileDate = new Date().toISOString().slice(0, 10);
    const areaPart = toKebabCase(lastRequest.learningArea) || "general";
    const filterPart = toKebabCase(activeDifficultyFilter) || "all";
    const filename = `maths-questions-${areaPart}-${filterPart}-${fileDate}.pdf`;

    doc.save(filename);
    statusElement.textContent = `Downloaded PDF: ${filename}`;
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
    errorElement.textContent = "";
    allQuestions = [];
    resultsElement.innerHTML = "";
    resultCountElement.textContent = "";
    activeDifficultyFilter = "all";
    updateToggleButtons();
    updateDownloadButtonState();

    try {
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
        countInput.value = String(safeCount);
    }
}

form.addEventListener("submit", fetchQuestions);
filterButtons.forEach((button) => button.addEventListener("click", handleFilterClick));
resultsElement.addEventListener("click", handleSolutionToggleClick);
if (downloadPdfButton) {
    downloadPdfButton.addEventListener("click", downloadQuestionsPdf);
}
updateToggleButtons();
updateDownloadButtonState();

