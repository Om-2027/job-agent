# JobFit Agent

A small Streamlit prototype that compares resume text with a job description,
shows overlapping and missing keywords, and estimates keyword coverage.

## Run locally

```bash
python -m venv .venv
```

Activate the virtual environment, then install and run:

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Current scope

- Accepts resume and job description text pasted into the app.
- Shows shared keywords, missing role keywords, and a simple coverage score.
- Does not upload or save the text, contact job sites, or submit applications.
- The score is a basic keyword overlap estimate, not a hiring prediction.

This is an initial project slice; job discovery, application tracking, and
tailored document generation are not implemented yet.
