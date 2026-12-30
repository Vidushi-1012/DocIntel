# DocIntel | Intelligent Document Processing Platform

<p align="center">
  **Transform unstructured documents into structured, searchable intelligence.**
</p>

<p align="center">
  AI-Powered Extraction • OCR • Smart Search • Human Verification • Analytics
</p>

---

## 1. Overview

**DocIntel** is an AI-powered document intelligence platform designed to automate document processing, information extraction, verification and retrieval.

It combines Google Gemini, Optical Character Recognition (OCR) and automated processing pipelines to extract meaningful information from invoices, receipts and other business documents.

Users can upload documents, extract structured information, review AI-generated results, correct inaccuracies and retrieve relevant information through an integrated search interface.

## 2. Key Features

- **Smart Document Upload:** Upload and manage PDF, JPG, JPEG and PNG documents.
- **AI-Powered Extraction:** Extract structured document information using Google Gemini.
- **OCR Processing:** Extract text from scanned documents using RapidOCR.
- **PDF Processing:** Extract embedded text using PyMuPDF.
- **Local Fallback:** Maintain extraction capability when AI processing fails.
- **Human Verification:** Review, edit and approve extracted fields.
- **Document Search:** Retrieve relevant document passages with source references.
- **Analytics Dashboard:** Monitor document activity and processing information.
- **Background Processing:** Persistent jobs, retries and interrupted-job recovery.
- **Secure Access:** JWT authentication and owner-scoped document operations.

## 3. System Architecture

DocIntel follows a modular architecture separating the frontend, backend API, document processing engine and data storage.

![DocIntel System Architecture](docs/screenshots/architecture.png)

### Architecture Components

| Component | Responsibility |
|---|---|
| Frontend | React-based user interface |
| Backend | FastAPI REST API |
| Authentication | JWT-based user authentication |
| Job Manager | Background processing and retries |
| PyMuPDF | PDF text extraction |
| RapidOCR | Scanned document text extraction |
| Gemini | Structured AI information extraction |
| Local Fallback | Alternative extraction when AI fails |
| Database | Document metadata and extracted information |
| Private Storage | Original uploaded documents |

## 4. Document Processing Workflow

The following flowchart illustrates how DocIntel processes documents from upload to final verification.

![DocIntel Document Processing Workflow](docs/screenshots/document-workflow.png)

### Processing Stages

1. **Upload:** Receive the document.
2. **Validation:** Check file format, size and integrity.
3. **Duplicate Detection:** Identify duplicates using SHA-256 hashing.
4. **Storage:** Store the original document privately.
5. **Job Creation:** Create a persistent background processing job.
6. **Text Extraction:** Extract text using PyMuPDF or RapidOCR.
7. **AI Extraction:** Generate structured information using Gemini.
8. **Fallback:** Apply local extraction when the AI response is unavailable or invalid.
9. **Indexing:** Organize extracted text into searchable chunks.
10. **Verification:** Allow users to review and correct extracted information.
11. **Approval:** Save verified document information.

## 5. Technology Stack

| Layer | Technologies |
|---|---|
| Frontend | React, JavaScript, Vite |
| Backend | Python, FastAPI |
| AI Provider | Google Gemini |
| PDF Extraction | PyMuPDF |
| OCR | RapidOCR |
| ORM | SQLAlchemy |
| Database | SQLite / PostgreSQL configuration |
| Cloud Database | Supabase PostgreSQL |
| Authentication | JWT |
| Storage | Private local / Supabase Storage |
| Containerization | Docker |
| Deployment | Vercel, Render |

## 6. Application Screenshots

### AI System
![AI System](docs/screenshots/AI-system.png)

AI-powered document interaction and information retrieval interface.

### Analytics
![Analytics](docs/screenshots/Analytics.png)

Visual insights into document activity, processing and verification.

### Dashboard
![Dashboard](docs/screenshots/Dashboard.png)

Centralized overview of uploaded documents and processing statuses.

### Document Details
![Document Details](docs/screenshots/Doc-details.png)

Document preview, extracted information and verification details.

### Signup Page
![Signup Page](docs/screenshots/Signup-page.png)

User registration and authentication interface.

### Document Upload
![Document Upload](docs/screenshots/Upload-docs.png)

Upload and manage documents for automated processing.

## 7. Database Architecture

The relational data model organizes document information, processing activities and verification records.

| Table | Purpose |
|---|---|
| `users` | User accounts |
| `documents` | Document metadata and ownership |
| `document_pages` | Extracted page-level text |
| `processing_jobs` | Background processing and retries |
| `extracted_fields` | AI-generated and verified fields |
| `verification_history` | Field correction and approval history |
| `document_chunks` | Searchable text passages |

### Database Relationships

```mermaid
erDiagram
    USERS ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--o{ DOCUMENT_PAGES : contains
    DOCUMENTS ||--o{ PROCESSING_JOBS : generates
    DOCUMENTS ||--o{ EXTRACTED_FIELDS : contains
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : indexes
    DOCUMENTS ||--o{ VERIFICATION_HISTORY : records

    USERS {
        string id PK
        string email
        string password_hash
    }

    DOCUMENTS {
        string id PK
        string owner_id FK
        string filename
        string sha256
        string status
    }

    PROCESSING_JOBS {
        string id PK
        string document_id FK
        string status
        int attempts
    }

    EXTRACTED_FIELDS {
        string id PK
        string document_id FK
        string field_name
        string ai_value
        string verified_value
    }
```

## 8. Security and Reliability

- JWT-based authentication.
- Owner-level document access restrictions.
- Protected document preview and download.
- File format and signature validation.
- SHA-256 duplicate detection.
- Private document storage.
- Environment-based secret management.
- Persistent background processing jobs.
- Retry handling with exponential backoff.
- Interrupted-job recovery.

## 9. Local Installation

### Prerequisites

- Python 3.11 or compatible version.
- Node.js and npm.
- Git.
- Docker (optional).

### Step 1: Clone Repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd DocIntel
```

### Step 2: Configure Environment

```powershell
Copy-Item .env.example .env
```

Add the required configuration values and API credentials.

### Step 3: Start Backend

```powershell
cd backend

python -m venv .venv

.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt

uvicorn app.main:app --reload
```

Backend API:

`http://localhost:8000`

API documentation:

`http://localhost:8000/docs`

### Step 4: Start Frontend

Open another terminal:

```powershell
cd frontend

npm install

npm run dev
```

Open the local URL displayed by Vite.

## 10. Docker Setup

Build the Docker services:

```bash
docker compose build
```

Start the containers:

```bash
docker compose up -d
```

Check running services:

```bash
docker compose ps
```

View logs:

```bash
docker compose logs -f
```

Stop services:

```bash
docker compose down
```

## 11. Deployment Architecture

The intended production deployment separates the frontend, backend API and background worker.

```mermaid
flowchart TD
    U["Users"] --> V["Vercel Frontend"]
    V --> R["Render API"]
    R --> W["Render Background Worker"]
    R --> DB[("Supabase PostgreSQL")]
    R --> S[("Supabase Private Storage")]
    W --> G["Google Gemini"]
    W --> DB
    W --> S
```

### Deployment Responsibilities

| Service | Responsibility |
|---|---|
| Vercel | Frontend hosting |
| Render Web Service | FastAPI backend |
| Render Worker | Background document processing |
| Supabase PostgreSQL | Persistent relational data |
| Supabase Storage | Private document storage |
| Google Gemini | AI-powered extraction |

Production database migrations, storage permissions, worker connectivity and persistence must be verified before deployment is considered complete.

## 12. Future Enhancements

- Advanced semantic search using embedding models.
- Multi-document comparison and reconciliation.
- Automated reporting and Excel exports.
- Role-based access control.
- Enhanced processing monitoring.
- Automated backups and recovery.
- Distributed worker scaling.

## 13. Project Information

| Field | Details |
|---|---|
| Project | DocIntel |
| Category | Full-Stack Development / Artificial Intelligence |
| Architecture | Modular Document Processing Platform |
| AI Provider | Google Gemini |
| Repository | [GitHub Repository](https://github.com/Vidushi-1012/DocIntel/) |
| Live Demo | [View Application](YOUR_DEPLOYED_FRONTEND_URL) |

---

<p align="center">
  **DocIntel — Turning Documents into Decisions.**
</p>
