# ResumeMentor AI

A local-only Python resume reviewer. Users upload a PDF/DOCX resume, choose a target role, paste a job description, and receive a recruiter-style report with ATS checks, skill gaps, bullet rewrites, and an improvement roadmap.

## Safety Notes

- No deployment is required.
- No paid API keys are used.
- No external network calls are made by the app.
- Uploaded files are saved only inside the local `uploads/` folder.

## Run Locally

```powershell
python app/server.py
```

Open:

```text
http://127.0.0.1:8000
```

## Features

- PDF/DOCX resume upload
- Resume parser for contact details, education, skills, projects, experience, and certifications
- ATS score checker
- Job-description and target-role matching
- Missing skills and weak keyword detection
- Bullet point improvement suggestions
- Recruiter-style review
- Personalized improvement roadmap

## Current Limitation

This MVP avoids paid AI APIs and third-party dependencies. DOCX parsing is solid for normal Word resumes. PDF parsing is best-effort and works better with text-based PDFs than scanned/image-only resumes.
