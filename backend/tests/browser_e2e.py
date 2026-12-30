"""Playwright browser end-to-end audit against real uvicorn + Vite servers.

Uses the locally installed Microsoft Edge (or Google Chrome / Playwright Chromium)
so no browser download is required. Creates temporary audit-* users and uploaded
documents, then removes only those audit users, documents and storage objects.

Coverage: protected routes, registration/login/logout, duplicate registration,
dashboard, responsive layouts (1440/1280/768/390), uploads (unsupported, loading,
success, duplicate), processing, document detail, direct-route refresh, preview,
download, review/approval, search, Ask AI, failed extraction + retry, cross-user
isolation, and Gemini-unavailable local fallback (second backend + Vite server).
"""

import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pymupdf
from PIL import Image
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
SCREENSHOT_DIR = Path(os.environ.get("TEMP", ".")) / "opencode" / "browser-e2e-screenshots"
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import settings  # noqa: E402
from app.db.base import engine  # noqa: E402
from app.storage.factory import get_storage  # noqa: E402

RUN_ID = uuid.uuid4().hex[:8]
EMAIL = f"audit-browser-{RUN_ID}@example.com"
EMAIL_B = f"audit-browser-other-{RUN_ID}@example.com"
EMAIL_FALLBACK = f"audit-browser-fallback-{RUN_ID}@example.com"
# EMAIL_FALLBACK lives only in the isolated fallback SQLite database.
AUDIT_EMAILS = [EMAIL, EMAIL_B]
PASSWORD = "AuditBrowserPass123!"
FILENAME = "Northstar GST Invoice.pdf"
BLANK_FILENAME = "blank-scan.png"
# Dedicated E2E ports so the test never collides with local dev servers on 8000/5173.
MAIN_BACKEND_URL = "http://127.0.0.1:8010"
MAIN_FRONTEND_URL = "http://127.0.0.1:5180"
MAIN_API_URL = f"{MAIN_BACKEND_URL}/api"
FALLBACK_BACKEND_URL = "http://127.0.0.1:8011"
FALLBACK_FRONTEND_URL = "http://127.0.0.1:5181"
FALLBACK_DATA_DIR = SCREENSHOT_DIR / "fallback-server-data"
CHECKED_FIELDS = {
    "vendor_name": "NORTHSTAR OFFICE SUPPLIES",
    "customer_name": "BLUEPEAK CONSULTING LLP",
    "invoice_number": "NS/2026-27/104",
    "invoice_date": "18-Dec-2026",
    "supplier_gstin": "07AABCN4821Q1Z5",
    "customer_gstin": "09AAEFB1298L1Z2",
    "taxable_value": "36,450.00",
    "igst": "6,126.00",
    "total_amount": "42,576.00",
}
INVOICE_LINES = [
    "TAX INVOICE",
    "NORTHSTAR OFFICE SUPPLIES",
    "Supplier GSTIN: 07AABCN4821Q1Z5",
    "Bill To: BLUEPEAK CONSULTING LLP",
    "Customer GSTIN: 09AAEFB1298L1Z2",
    "Invoice No: NS/2026-27/104",
    "Invoice Date: 18-Dec-2026",
    "Description: Office stationery Qty 30 @ 1,215.00 36,450.00",
    "Taxable Value: 36,450.00",
    "IGST @ 16.8%: 6,126.00",
    "Grand Total: 42,576.00",
]

FAILURES: list[str] = []
PASSES = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global PASSES
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label}" + (f" :: {detail}" if detail else ""), flush=True)
    if condition:
        PASSES += 1
    else:
        FAILURES.append(label)


def wait_ready(url: str, timeout: float = 45) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=2).status_code < 500:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        if os.name == "nt":
            # Kill the whole tree: npm.cmd spawns node/vite child processes.
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
        elif proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    except Exception:
        pass


def make_invoice_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 70), "\n".join(INVOICE_LINES), fontsize=10)
    doc.save(str(path))
    doc.close()


def make_blank_png(path: Path) -> None:
    """A valid PNG with no readable text: passes upload validation, fails extraction."""
    Image.new("RGB", (96, 96), "white").save(path)


def launch_browser(p):
    for channel in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=channel, headless=True), channel
        except Exception:
            continue
    return p.chromium.launch(headless=True), "playwright-chromium"


def register_via_ui(page, base_url: str, email: str) -> None:
    from playwright.sync_api import expect

    page.goto(f"{base_url}/login", wait_until="domcontentloaded", timeout=60000)
    expect(page.get_by_role("heading", name="Sign in to your workspace")).to_be_visible(timeout=20000)
    page.get_by_role("button", name="Create an account").click()
    expect(page.get_by_role("heading", name="Create your account")).to_be_visible(timeout=10000)
    page.fill("#email", email)
    page.fill("#password", PASSWORD)
    page.get_by_role("button", name="Create account").click()


def cleanup() -> None:
    keys: list[str] = []
    try:
        with engine.begin() as conn:
            for email in AUDIT_EMAILS:
                keys.extend(
                    conn.execute(
                        text("SELECT d.storage_key FROM documents d JOIN users u ON u.id=d.owner_id WHERE u.email=:e"),
                        {"e": email},
                    ).scalars().all()
                )
                conn.execute(text("DELETE FROM users WHERE email=:e"), {"e": email})
        storage = get_storage()
        for key in keys:
            try:
                storage.delete(key)
            except Exception as exc:
                print(f"[WARN] storage cleanup {key}: {exc}", flush=True)
        with engine.connect() as conn:
            remaining = 0
            for email in AUDIT_EMAILS:
                remaining += conn.execute(text("SELECT count(*) FROM users WHERE email=:e"), {"e": email}).scalar()
        check("audit users, documents and storage objects cleaned up", remaining == 0, f"remaining={remaining}, storage_deleted={len(keys)}")
    except Exception as exc:
        check("audit cleanup", False, str(exc))


def assert_no_overflow(page, label: str) -> None:
    metrics = page.evaluate(
        "() => ({scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth})"
    )
    check(f"responsive no horizontal overflow ({label})", metrics["scroll"] <= metrics["client"] + 2, str(metrics))


def run() -> int:
    from playwright.sync_api import expect, sync_playwright

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = SCREENSHOT_DIR / FILENAME
    make_invoice_pdf(pdf_path)
    blank_png = SCREENSHOT_DIR / BLANK_FILENAME
    make_blank_png(blank_png)

    backend_env = os.environ.copy()
    backend_env.update({
        "WORKER_ENABLED": "true",
        "APP_CORS_ORIGINS": f"{MAIN_FRONTEND_URL},http://localhost:5180",
    })
    ui_env = os.environ.copy()
    ui_env["VITE_API_BASE_URL"] = MAIN_API_URL
    backend = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--app-dir", "backend",
         "--host", "127.0.0.1", "--port", "8010"],
        cwd=str(ROOT), env=backend_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    npm = shutil.which("npm") or "npm.cmd"
    frontend = subprocess.Popen(
        [npm, "run", "dev", "--prefix", "frontend", "--", "--host", "127.0.0.1", "--port", "5180", "--strictPort"],
        cwd=str(ROOT), env=ui_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    fallback_backend = None
    fallback_frontend = None

    try:
        check("uvicorn ready", wait_ready(f"{MAIN_BACKEND_URL}/api/health"))
        check("Vite ready", wait_ready(f"{MAIN_FRONTEND_URL}/"))

        with sync_playwright() as p:
            browser, channel = launch_browser(p)
            check("Playwright browser launched", True, channel)

            # --- Protected routes require authentication (anonymous browser context) ---
            anon_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            anon_page = anon_ctx.new_page()
            anon_errors: list[str] = []
            anon_page.on("pageerror", lambda exc: anon_errors.append(str(exc)))
            anon_page.goto(f"{MAIN_FRONTEND_URL}/documents", wait_until="domcontentloaded", timeout=60000)
            expect(anon_page.get_by_role("heading", name="Sign in to your workspace")).to_be_visible(timeout=20000)
            check("protected route redirects anonymous user to login", "/login" in anon_page.url, anon_page.url)
            anon_page.goto(
                f"{MAIN_FRONTEND_URL}/documents/00000000-0000-0000-0000-000000000000",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            expect(anon_page.get_by_role("heading", name="Sign in to your workspace")).to_be_visible(timeout=20000)
            check("nested protected route redirects anonymous user to login", "/login" in anon_page.url, anon_page.url)
            check("no page errors on anonymous routes", not anon_errors, "; ".join(anon_errors[:2]))
            anon_ctx.close()

            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            # --- Registration + error state ---
            page.goto(f"{MAIN_FRONTEND_URL}/login", wait_until="domcontentloaded", timeout=60000)
            expect(page.get_by_role("heading", name="Sign in to your workspace")).to_be_visible()
            check("login page loaded", True)
            check("no stale OpenAI/Groq UI text", "openai" not in page.content().lower() and "groq" not in page.content().lower())

            page.fill("#email", EMAIL)
            page.fill("#password", "WrongPassword123!")
            page.get_by_role("button", name="Sign in", exact=True).click()
            expect(page.locator(".form-error")).to_be_visible(timeout=15000)
            check("login error state", "Incorrect email or password." in page.locator(".form-error").inner_text())

            page.get_by_role("button", name="Create an account").click()
            expect(page.get_by_role("heading", name="Create your account")).to_be_visible()
            page.fill("#email", EMAIL)
            page.fill("#password", PASSWORD)
            page.get_by_role("button", name="Create account").click()
            expect(page.get_by_role("heading", name="Overview")).to_be_visible(timeout=20000)
            check("registration succeeded and dashboard loaded", True)
            check("sidebar shows registered email", EMAIL in page.locator(".sidebar").inner_text())
            expect(page.locator(".sidebar-status")).to_contain_text("Workspace connected", timeout=15000)
            check("backend health connected", True)

            # --- Dashboard: processing activity (real data) replaces technical processing card ---
            expect(page.get_by_text("Processing activity").first).to_be_visible(timeout=15000)
            check("dashboard shows processing activity section", True)
            check("dashboard technical processing insights card removed", page.get_by_text("Processing insights").count() == 0)

            # --- Responsive layouts & loading/empty states ---
            for label, width, height in [("desktop 1440", 1440, 900), ("laptop 1280", 1280, 800), ("tablet 768", 768, 1024), ("mobile 390", 390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                page.screenshot(path=str(SCREENSHOT_DIR / f"dashboard-{width}.png"), full_page=False)
                assert_no_overflow(page, f"dashboard {label}")
            page.set_viewport_size({"width": 390, "height": 844})
            menu = page.locator('button[aria-label="Open navigation"]')
            check(
                "mobile menu visible at 390px",
                menu.count() == 1 and menu.is_visible(),
                f"count={menu.count()}, display={menu.evaluate('(e) => getComputedStyle(e).display') if menu.count() else 'missing'}, width={page.evaluate('() => innerWidth')}",
            )
            menu.click()
            check("mobile navigation opens", "sidebar-open" in (page.locator(".sidebar").get_attribute("class") or ""))
            page.locator(".sidebar-nav").get_by_role("link", name="All documents").click()
            expect(page.get_by_role("heading", name="Documents", exact=True)).to_be_visible()
            page.set_viewport_size({"width": 1440, "height": 900})
            expect(page.get_by_text("Upload a PDF or image to begin extracting structured information.")).to_be_visible(timeout=15000)
            check("empty documents state", True)

            # --- Upload: error state, loading state, success state, duplicate state ---
            bad_file = SCREENSHOT_DIR / "not-a-pdf.txt"
            bad_file.write_text("plain text", encoding="utf-8")
            page.locator(".dropzone input[type=file]").set_input_files(str(bad_file))
            expect(page.locator(".dropzone-error")).to_be_visible(timeout=10000)
            check("unsupported upload error state", "Only PDF, JPG/JPEG, and PNG files are supported." in page.locator(".dropzone-error").inner_text())

            def slow_upload(route):
                time.sleep(1.5)
                route.continue_()

            page.route("**/api/documents/upload", slow_upload)
            page.locator(".dropzone input[type=file]").set_input_files(str(pdf_path))
            expect(page.get_by_role("button", name="Uploading…")).to_be_visible(timeout=10000)
            check("upload loading state", True)
            page.unroute("**/api/documents/upload", slow_upload)
            expect(page.get_by_role("button", name=FILENAME, exact=True)).to_be_visible(timeout=20000)
            check("upload success state", True)

            # --- Duplicate invoice upload returns and opens the existing document ---
            page.locator(".dropzone input[type=file]").set_input_files(str(pdf_path))
            expect(page.locator(".toast").filter(has_text="Duplicate file detected")).to_be_visible(timeout=15000)
            expect(page.get_by_role("heading", name=FILENAME, exact=True)).to_be_visible(timeout=20000)
            check("duplicate invoice upload detected and existing document opened", "/documents/" in page.url, page.url)

            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT d.id, d.storage_key, d.filename, d.owner_id FROM documents d JOIN users u ON u.id=d.owner_id WHERE u.email=:e"),
                    {"e": EMAIL},
                ).all()
            check("duplicate invoice upload kept one document record", len(rows) == 1, f"rows={len(rows)}")
            doc_id, storage_key, stored_filename, owner_id = rows[0]
            expected_key = f"{owner_id}/"
            check("original filename stored in database", stored_filename == FILENAME, stored_filename)
            check("storage key scopes original filename", storage_key.startswith(expected_key) and storage_key.endswith("/Northstar_GST_Invoice.pdf") and len(storage_key.split("/")) == 3, storage_key)
            check("Supabase Storage object accessible", get_storage().get(storage_key).startswith(b"%PDF-"))

            # --- Document detail, processing, fields, preview ---
            expect(page.get_by_role("heading", name=FILENAME, exact=True)).to_be_visible(timeout=30000)
            # DocumentDetail auto-polls every 4s while the worker processes the upload.
            page.wait_for_function(
                """() => {
                    const text = (document.querySelector('.detail-heading .badge')?.textContent || '').trim().toLowerCase();
                    return ['review required', 'review_required', 'verified'].includes(text);
                }""",
                timeout=180000,
            )
            status = page.locator(".detail-heading .badge").first.inner_text().strip().lower()
            check("document processed to review/verified", status in ("review required", "review_required", "verified"), status)
            body_text = page.locator(".detail-heading").inner_text()
            check("processing method shown", "Gemini extraction" in body_text or "Local extraction fallback" in body_text, body_text[:160])
            for field_name, expected in CHECKED_FIELDS.items():
                value = page.locator(f"textarea[id$='-{field_name}']").first.input_value()
                check(f"browser field {field_name}", value == expected, value)
            page.wait_for_function(
                "() => [...document.querySelectorAll('img')].some(i => i.complete && i.naturalWidth > 0)",
                timeout=30000,
            )
            check("preview PNG rendered", True)

            # --- Direct nested-route refresh (SPA history fallback + protected state restore) ---
            page.goto(f"{MAIN_FRONTEND_URL}/documents/{doc_id}?tab=jobs", wait_until="domcontentloaded", timeout=60000)
            expect(page.get_by_role("heading", name=FILENAME, exact=True)).to_be_visible(timeout=30000)
            expect(page.locator(".tab-button.active")).to_have_text("Processing jobs", timeout=15000)
            check("direct nested-route refresh restores document detail tab", True)
            page.get_by_role("button", name="Extracted fields").click()
            expect(page.locator("textarea[id$='-vendor_name']").first).to_be_visible(timeout=15000)
            page.wait_for_function(
                "() => [...document.querySelectorAll('img')].some(i => i.complete && i.naturalWidth > 0)",
                timeout=30000,
            )
            check("preview rendered after route refresh", True)

            for label, width, height in [("laptop 1280", 1280, 800), ("tablet 768", 768, 1024), ("mobile 390", 390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                assert_no_overflow(page, f"document detail {label}")
            page.set_viewport_size({"width": 1440, "height": 900})

            # --- Download from Documents list ---
            page.get_by_role("button", name="Documents", exact=True).click()
            expect(page.get_by_role("heading", name="Documents", exact=True)).to_be_visible()
            downloads: list = []
            page.on("download", lambda dl: downloads.append(dl))
            with page.expect_response(lambda r: "/download" in r.url, timeout=25000) as resp_info:
                page.get_by_role("button", name=f"Download {FILENAME}").click()
            resp = resp_info.value
            body = resp.body()
            if downloads:
                dl_path = SCREENSHOT_DIR / "downloaded-invoice.pdf"
                downloads[0].save_as(str(dl_path))
                check("download PDF received", resp.status == 200 and dl_path.stat().st_size > 1000 and body.startswith(b"%PDF") and downloads[0].suggested_filename == FILENAME,
                      f"download event, {dl_path.stat().st_size} bytes, {downloads[0].suggested_filename}")
            else:
                check("download PDF received", resp.status == 200 and len(body) > 1000 and body.startswith(b"%PDF"),
                      f"browser fetch response {resp.status}, {len(body)} bytes (no Playwright download event)")

            # --- Review & document approval ---
            page.get_by_role("link", name="Review & verify").click()
            expect(page.locator(".review-editor")).to_be_visible(timeout=15000)
            page.locator("textarea[id$='-invoice_number']").first.fill("NS/2026-27/104-BROWSER")
            page.get_by_role("button", name="Save changes (1)").click()
            expect(page.locator(".toast").first).to_be_visible(timeout=15000)
            page.get_by_role("button", name="Approve document").click()
            expect(page.locator(".toast").last).to_contain_text("Document verified.", timeout=15000)
            expect(page.get_by_role("heading", name="Nothing to review")).to_be_visible(timeout=15000)
            check("review correction and approval (queue cleared)", True)
            page.get_by_role("link", name="Browse documents").click()
            expect(page.get_by_role("button", name=FILENAME, exact=True)).to_be_visible(timeout=15000)
            page.get_by_role("button", name=FILENAME, exact=True).click()
            expect(page.locator("textarea[id$='-invoice_number']").first).to_have_value("NS/2026-27/104-BROWSER", timeout=15000)
            expect(page.locator(".detail-heading .badge").first).to_have_text("Verified", timeout=15000)
            check("approved correction persisted in document detail", True)
            page.get_by_role("link", name="Overview").click()

            # --- Dashboard: processing activity with real job metrics ---
            expect(page.get_by_role("heading", name="Overview")).to_be_visible(timeout=15000)
            activity_card = page.locator(".card", has_text="Processing activity")
            expect(activity_card).to_be_visible(timeout=15000)
            expect(activity_card).to_contain_text("Processed today", timeout=15000)
            check("processing activity metrics displayed from real jobs", activity_card.inner_text().find("100%") >= 0, activity_card.inner_text()[:200].replace("\n", " | "))

            # --- Search ---
            page.get_by_role("link", name="AI Search").click()
            page.get_by_role("searchbox", name="Search your documents").fill("NORTHSTAR OFFICE SUPPLIES")
            page.get_by_role("button", name="Search", exact=True).click()
            expect(page.locator(".result-item").first).to_be_visible(timeout=20000)
            check("search results displayed", page.locator(".result-item").count() >= 1)

            # --- Ask AI ---
            page.get_by_role("link", name="Ask AI").click()
            page.locator("#ask-question").fill("What is the total amount on this invoice?")
            page.get_by_role("button", name="Ask", exact=True).click()
            grounded = page.locator(".message-assistant", has_text="Source-grounded").last
            expect(grounded).to_be_visible(timeout=25000)
            answer_text = grounded.inner_text()
            check("Ask AI grounded answer", "Source-grounded" in answer_text and len(answer_text) > 60, answer_text[:180].replace("\n", " "))
            check("Ask AI citations", page.locator(".citation-link").count() >= 1)

            # --- Logout, duplicate registration rejection, login again ---
            page.locator(".topbar-avatar").click()
            page.get_by_role("button", name="Sign out").click()
            expect(page.get_by_role("heading", name="Sign in to your workspace")).to_be_visible(timeout=15000)
            check("logout returned to login", "/login" in page.url)

            page.get_by_role("button", name="Create an account").click()
            expect(page.get_by_role("heading", name="Create your account")).to_be_visible()
            page.fill("#email", EMAIL)
            page.fill("#password", PASSWORD)
            page.get_by_role("button", name="Create account").click()
            expect(page.locator(".form-error")).to_be_visible(timeout=15000)
            check("duplicate registration rejected", "already exists" in page.locator(".form-error").inner_text(), page.locator(".form-error").inner_text())

            page.locator(".auth-switch button").click()
            expect(page.get_by_role("heading", name="Sign in to your workspace")).to_be_visible()
            page.fill("#email", EMAIL)
            page.fill("#password", PASSWORD)
            page.get_by_role("button", name="Sign in", exact=True).click()
            expect(page.get_by_role("heading", name="Overview")).to_be_visible(timeout=20000)
            check("login after logout", EMAIL in page.locator(".sidebar").inner_text())

            # --- Cross-user isolation (second signed-in browser context) ---
            ctx_b = browser.new_context(viewport={"width": 1280, "height": 800})
            page_b = ctx_b.new_page()
            errors_b: list[str] = []
            page_b.on("pageerror", lambda exc: errors_b.append(str(exc)))
            register_via_ui(page_b, MAIN_FRONTEND_URL, EMAIL_B)
            expect(page_b.get_by_role("heading", name="Overview")).to_be_visible(timeout=20000)
            check("second audit user registered", EMAIL_B in page_b.locator(".sidebar").inner_text())
            token_b = page_b.evaluate("() => localStorage.getItem('docintel_token')")
            statuses = page_b.evaluate(
                """async ({apiBase, docId, token}) => {
                    const headers = { Authorization: `Bearer ${token}` };
                    const req = async (method, path, body) => {
                        const res = await fetch(apiBase + path, {
                            method,
                            headers: body ? { ...headers, 'Content-Type': 'application/json' } : headers,
                            body: body ? JSON.stringify(body) : undefined,
                        });
                        return res.status;
                    };
                    const list = await fetch(apiBase + '/documents', { headers }).then((r) => r.json());
                    return {
                        listCount: list.length,
                        detail: await req('GET', `/documents/${docId}`),
                        preview: await req('GET', `/documents/${docId}/preview`),
                        download: await req('GET', `/documents/${docId}/download`),
                        retry: await req('POST', `/documents/${docId}/retry`),
                        review: await req('POST', `/documents/${docId}/review`, { corrections: [], approve_document: true }),
                        del: await req('DELETE', `/documents/${docId}`),
                    };
                }""",
                {"apiBase": MAIN_API_URL, "docId": doc_id, "token": token_b},
            )
            expected_denied = {"listCount": 0, "detail": 404, "preview": 404, "download": 404, "retry": 404, "review": 404, "del": 404}
            check("cross-user API access blocked on every document endpoint", statuses == expected_denied, str(statuses))
            page_b.goto(f"{MAIN_FRONTEND_URL}/documents/{doc_id}", wait_until="domcontentloaded", timeout=60000)
            expect(page_b.locator(".error-panel")).to_be_visible(timeout=20000)
            page_b_text = page_b.locator("body").inner_text().upper()
            check(
                "cross-user document route shows not found without leaking data",
                "NOT FOUND" in page_b.locator(".error-panel").inner_text().upper() and "NORTHSTAR" not in page_b_text,
                page_b.locator(".error-panel").inner_text()[:100],
            )
            check("no page errors for second user", not errors_b, "; ".join(errors_b[:2]))
            ctx_b.close()

            # --- Failed extraction state + retry ---
            page.locator(".sidebar-nav").get_by_role("link", name="All documents").click()
            expect(page.get_by_role("heading", name="Documents", exact=True)).to_be_visible(timeout=15000)
            page.locator(".dropzone input[type=file]").set_input_files(str(blank_png))
            expect(page.get_by_role("button", name=BLANK_FILENAME, exact=True)).to_be_visible(timeout=20000)
            check("blank image accepted and queued", True)
            page.get_by_role("button", name=BLANK_FILENAME, exact=True).click()
            expect(page.get_by_role("heading", name=BLANK_FILENAME, exact=True)).to_be_visible(timeout=20000)
            page.wait_for_function(
                """() => (document.querySelector('.detail-heading .badge')?.textContent || '').trim().toLowerCase() === 'failed'""",
                timeout=150000,
            )
            check("failed extraction status shown in document detail", True)
            expect(page.locator(".error-panel")).to_be_visible(timeout=10000)
            check("failed extraction error panel shown", "failed" in page.locator(".error-panel").first.inner_text().lower(), page.locator(".error-panel").first.inner_text()[:120])
            retry_button = page.get_by_role("button", name="Retry processing")
            expect(retry_button).to_be_visible()
            retry_button.click()
            expect(page.locator(".toast").filter(has_text="Processing re-queued.")).to_be_visible(timeout=10000)
            check("failed document retry action accepted", True)

            check("no uncaught browser page errors", not page_errors, "; ".join(page_errors[:3]))
            context.close()

            # --- Gemini unavailable -> clearly labelled local fallback (second backend + Vite) ---
            stop_proc(frontend)
            stop_proc(backend)
            frontend = None
            backend = None

            # Isolated SQLite + local storage so no other worker connected to the
            # live Supabase database can claim this synthetic job.
            shutil.rmtree(FALLBACK_DATA_DIR, ignore_errors=True)
            FALLBACK_DATA_DIR.mkdir(parents=True, exist_ok=True)
            fallback_env = os.environ.copy()
            fallback_env.update({
                "APP_ENV": "development",
                "DATABASE_URL": f"sqlite:///{(FALLBACK_DATA_DIR / 'fallback.db').as_posix()}",
                "STORAGE_BACKEND": "local",
                "LOCAL_STORAGE_PATH": str(FALLBACK_DATA_DIR / "files"),
                "AUTH_MODE": "local",
                "LOCAL_JWT_SECRET": "audit-fallback-local-jwt-secret-0123456789abcdef",
                "GEMINI_API_KEY": "invalid-test-key-for-local-fallback-e2e",
                "AI_PROVIDER": "auto",
                "WORKER_ENABLED": "true",
                "WORKER_POLL_SECONDS": "0.5",
                "APP_CORS_ORIGINS": f"{FALLBACK_FRONTEND_URL},http://localhost:5181",
            })
            fallback_backend = subprocess.Popen(
                [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--app-dir", "backend",
                 "--host", "127.0.0.1", "--port", "8011"],
                cwd=str(ROOT), env=fallback_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            fallback_ui_env = os.environ.copy()
            fallback_ui_env["VITE_API_BASE_URL"] = f"{FALLBACK_BACKEND_URL}/api"
            fallback_frontend = subprocess.Popen(
                [npm, "run", "dev", "--prefix", "frontend", "--", "--host", "127.0.0.1", "--port", "5181", "--strictPort"],
                cwd=str(ROOT), env=fallback_ui_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            check("fallback uvicorn ready", wait_ready(f"{FALLBACK_BACKEND_URL}/api/health"))
            check("fallback Vite ready", wait_ready(f"{FALLBACK_FRONTEND_URL}/"))
            fb_health = httpx.get(f"{FALLBACK_BACKEND_URL}/api/health", timeout=10).json()
            check(
                "fallback backend configured for Gemini on isolated SQLite/local storage",
                fb_health.get("ai_mode") == "gemini"
                and fb_health.get("database_mode") == "sqlite_dev_fallback"
                and fb_health.get("storage_backend") == "local",
                str(fb_health)[:200],
            )

            fb_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            fb_page = fb_ctx.new_page()
            fb_errors: list[str] = []
            fb_page.on("pageerror", lambda exc: fb_errors.append(str(exc)))
            register_via_ui(fb_page, FALLBACK_FRONTEND_URL, EMAIL_FALLBACK)
            expect(fb_page.get_by_role("heading", name="Overview")).to_be_visible(timeout=20000)
            check("fallback user registered against fallback backend", EMAIL_FALLBACK in fb_page.locator(".sidebar").inner_text())
            check("no stale provider text in cross-origin frontend", "openai" not in fb_page.content().lower() and "groq" not in fb_page.content().lower())
            fb_page.locator(".sidebar-nav").get_by_role("link", name="All documents").click()
            expect(fb_page.get_by_role("heading", name="Documents", exact=True)).to_be_visible(timeout=15000)
            fb_page.locator(".dropzone input[type=file]").set_input_files(str(pdf_path))
            expect(fb_page.get_by_role("button", name=FILENAME, exact=True)).to_be_visible(timeout=20000)
            fb_page.get_by_role("button", name=FILENAME, exact=True).click()
            expect(fb_page.get_by_role("heading", name=FILENAME, exact=True)).to_be_visible(timeout=30000)
            fb_page.wait_for_function(
                """() => {
                    const text = (document.querySelector('.detail-heading .badge')?.textContent || '').trim().toLowerCase();
                    return ['review required', 'review_required', 'verified'].includes(text);
                }""",
                timeout=180000,
            )
            fb_heading = fb_page.locator(".detail-heading").inner_text()
            check("Gemini unavailable falls back to labelled local extraction", "Local extraction fallback" in fb_heading, fb_heading[:180].replace("\n", " | "))
            fb_banner = fb_page.locator(".warn-banner")
            expect(fb_banner).to_be_visible(timeout=10000)
            check("local fallback warning banner visible", "Local extraction fallback" in fb_banner.inner_text(), fb_banner.inner_text()[:160])
            check("local fallback extracts vendor_name", fb_page.locator("textarea[id$='-vendor_name']").first.input_value() == "NORTHSTAR OFFICE SUPPLIES", fb_page.locator("textarea[id$='-vendor_name']").first.input_value())
            check("local fallback extracts invoice_number", fb_page.locator("textarea[id$='-invoice_number']").first.input_value() == "NS/2026-27/104", fb_page.locator("textarea[id$='-invoice_number']").first.input_value())
            check("local fallback extracts total_amount", fb_page.locator("textarea[id$='-total_amount']").first.input_value() == "42,576.00", fb_page.locator("textarea[id$='-total_amount']").first.input_value())
            check("local fallback extracts tax_amount from IGST", fb_page.locator("textarea[id$='-tax_amount']").first.input_value() == "6,126.00", fb_page.locator("textarea[id$='-tax_amount']").first.input_value())
            check("no page errors in local fallback flow", not fb_errors, "; ".join(fb_errors[:3]))
            fb_ctx.close()
            browser.close()
    finally:
        for proc in (fallback_frontend, fallback_backend, frontend, backend):
            stop_proc(proc)
        cleanup()
        shutil.rmtree(FALLBACK_DATA_DIR, ignore_errors=True)

    print(f"=== BROWSER E2E: {PASSES} passed, {len(FAILURES)} failed ===")
    if FAILURES:
        print("FAILURES:", FAILURES)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(run())
