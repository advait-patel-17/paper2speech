# paper2speech
Web app to that takes in a tech report / paper in pdf form and compiles an audio recording of the paper.

## Development

Backend (Python 3.12, managed with [uv](https://docs.astral.sh/uv/)):

    cd backend
    uv sync
    uv run uvicorn app.main:app --reload --port 8000

Then open http://localhost:8000.
