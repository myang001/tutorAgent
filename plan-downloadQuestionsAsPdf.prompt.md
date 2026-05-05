## Plan: Download questions as PDF

Add a simple PDF export flow to the existing browser UI so users can download the currently generated questions, including selected learning area, question count, and difficulty context. The lowest-friction MVP is client-side PDF generation from the already-fetched results, which avoids adding a new API endpoint and keeps the current FastAPI backend unchanged except for static asset support already in place.

### Steps
1. Add an export control to [app/static/index.html](app/static/index.html) near `#results` and `#result-count`.
2. Add a PDF library dependency approach in [app/static/index.html](app/static/index.html) or [requirements.txt](requirements.txt), depending on client-side vs server-side export choice.
3. Extend [app/static/app.js](app/static/app.js) to store export metadata from `learning-area`, `count`, `difficulty`, and current filtered questions.
4. Implement `downloadPdf` in [app/static/app.js](app/static/app.js) to format title, filters, and question list into a PDF.
5. Update [app/static/styles.css](app/static/styles.css) so the download button matches the existing toolbar and disabled states.
6. Add UI coverage in [tests/test_ui.py](tests/test_ui.py) and document usage in [README.md](README.md).

### Further Considerations
1. MVP choice: client-side PDF export is simplest; server-side PDF endpoint is better if branding/templates matter later.
2. Export scope: download all fetched questions or only the currently filtered ones? Recommendation: current filtered view.
3. PDF content: questions only, or include header metadata (`learning_area`, `difficulty`, generated date)? Recommendation: include metadata.

