# route-lectures-tool

to make every thing clear to you


Telegram bot + free pipeline that analyzes and compares recorded lectures of the Route Data Analysis
diploma: minute-by-minute timeline, tasks, terms, what was shown but not said, "what your lecturer
did NOT say that others did", which video explains more clearly, and a full-lecture PDF with screenshots.

- `apps_script/`  Telegram bot (Google Apps Script): menus, Drive scan, Sheet map, starts GitHub jobs
- `pipeline/`     Python job run by GitHub Actions: ffmpeg chunks, speech to text (free engines, strongest first),
                  keyframes + OCR, AI analysis with a fallback chain, comparison, PDFs, Telegram delivery
- `.github/workflows/analyze.yml`  the job (input is only a random job id; no course content in logs)
- `docs/SETUP_AR.md`  step-by-step setup guide (Egyptian Arabic)

Tests (offline, every outside service faked):

```
pip install -r pipeline/requirements-dev.txt      # plus ffmpeg, tesseract-ocr(+ara), espeak-ng
python -m pytest -q pipeline/tests               # pipeline units, end-to-end job, bot+pipeline together
node apps_script/tests/run_tests.js              # bot scenarios
```
