const form = document.getElementById("question-form");
const learningAreaInput = document.getElementById("learning-area");
const countInput = document.getElementById("count");
const difficultyInput = document.getElementById("difficulty");
const submitButton = document.getElementById("submit-button");
const statusElement = document.getElementById("status");
const errorElement = document.getElementById("error");
const resultsElement = document.getElementById("results");
const resultCountElement = document.getElementById("result-count");

function escapeHtml(value) {
    return value
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
}

function renderQuestions(questions) {
    if (!questions.length) {
        resultsElement.innerHTML = "";
        resultCountElement.textContent = "0 questions";
        return;
    }

    resultsElement.innerHTML = questions
        .map(
            (item) => `
                <li>
                    <article class="question-card">
                        <p class="question-text">${escapeHtml(item.question)}</p>
                        <span class="question-meta">Difficulty: ${escapeHtml(item.difficulty)}</span>
                    </article>
                </li>
            `
        )
        .join("");

    resultCountElement.textContent = `${questions.length} question${questions.length === 1 ? "" : "s"}`;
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

    submitButton.disabled = true;
    statusElement.textContent = "Generating questions...";
    errorElement.textContent = "";
    resultsElement.innerHTML = "";
    resultCountElement.textContent = "";

    try {
        const response = await fetch(`/questions?${params.toString()}`);
        const payload = await response.json();

        if (!response.ok) {
            const detail = payload?.detail ?? "Unable to generate questions.";
            throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail, null, 2));
        }

        renderQuestions(Array.isArray(payload) ? payload : []);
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

