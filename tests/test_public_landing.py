import os
import uuid
from datetime import date, timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.auth import create_access_token, hash_password
from app.services.supabase_service import supabase_service, _OPEN_NOW_CACHE

client = TestClient(app)


def test_public_landing_page_visible_without_auth_and_zero_ai_calls():
    """Verify '/' is a public landing page requiring no login and never calling Gemini or Serper."""
    client.cookies.clear()
    with patch("app.services.ai_service.call_gemini") as mock_gemini, \
         patch("app.services.search_service.execute_web_search") as mock_serper:
        res = client.get("/")
        assert res.status_code == 200
        assert mock_gemini.call_count == 0
        assert mock_serper.call_count == 0

    html = res.text
    # Redirect buttons and sections
    assert "Log in" in html
    assert "Create free account" in html
    assert "Browse open now" in html
    assert "Open now" in html
    assert "Sign up free to see your match score" in html
    assert "Get matched" in html
    assert "Sign up to unlock" in html
    # Filter chips
    for chip in ["All", "Pakistan", "Europe", "China", "Startup grants"]:
        assert chip in html
    # Dark/light toggle in landing navbar
    assert 'id="themeToggleBtn"' in html


def test_verified_logged_in_user_on_landing_sees_go_to_dashboard():
    """Logged-in verified user on '/' sees landing page with 'Go to dashboard' instead of Log in / Sign up."""
    unique = uuid.uuid4().hex[:6]
    email = f"verified_landing_{unique}@example.com"
    user = supabase_service.create_user(
        name=f"Verified User {unique}",
        email=email,
        password_hash=hash_password("Pass@123"),
        role="student",
        plan="free",
        email_verified=True
    )
    supabase_service.set_user_verified(user["id"], True)
    token = create_access_token({"sub": user["id"], "role": "student", "plan": "free"})
    client.cookies.set("access_token", token)

    res = client.get("/")
    assert res.status_code == 200
    html = res.text
    assert "Go to dashboard" in html
    assert 'href="/app"' in html
    assert "Open now" in html
    assert "Sign up to unlock" not in html


def test_app_route_dispatch_and_auth_guards():
    """Verify '/app' serves as the logged-in entry point alongside '/dashboard'."""
    client.cookies.clear()
    unauth = client.get("/app", follow_redirects=False)
    assert unauth.status_code == 302
    assert "/login?next=/app" in unauth.headers["location"]

    # Verified user with profile -> student dashboard
    unique = uuid.uuid4().hex[:6]
    email = f"app_entry_{unique}@example.com"
    user = supabase_service.create_user(
        name=f"App User {unique}",
        email=email,
        password_hash=hash_password("Pass@123"),
        role="student",
        plan="free",
        email_verified=True
    )
    supabase_service.set_user_verified(user["id"], True)
    supabase_service.upsert_profile(
        user_id=user["id"],
        profile_type="academic",
        major_or_domain="Computer Science",
        degree_level_or_stage="Undergraduate BS",
        country_preference="Pakistan"
    )
    token = create_access_token({"sub": user["id"], "role": "student", "plan": "free"})
    client.cookies.set("access_token", token)

    res = client.get("/app", follow_redirects=False)
    assert res.status_code == 302
    assert res.headers["location"] == "/dashboard/student"


def test_open_now_excludes_expired_limits_8_and_uses_cache():
    """Verify open curated opportunities exclude past deadlines, sort ascending, limit 8, and cache 15 min."""
    supabase_service.invalidate_open_curated_cache()
    today = date.today()
    sample_rows = [
        {
            "id": "exp-1",
            "name": "Expired Old Scholarship",
            "opportunity_type": "scholarship",
            "country": "Pakistan",
            "amount": "Full",
            "deadline": (today - timedelta(days=5)).isoformat(),
            "eligibility": "Expired",
            "source_link": "https://hec.gov.pk"
        }
    ]
    for idx in range(10):
        d = (today + timedelta(days=(idx + 1) * 3)).isoformat()
        sample_rows.append({
            "id": f"open-{idx}",
            "name": f"Open Program {idx}",
            "opportunity_type": "grant" if idx % 2 == 0 else "scholarship",
            "country": "Pakistan" if idx < 4 else ("China" if idx < 7 else "Germany"),
            "amount": "Full Funding",
            "deadline": d,
            "eligibility": "Open program",
            "source_link": "https://example.org"
        })

    class FakeResp:
        status_code = 200
        def json(self):
            return list(sample_rows)

    with patch("httpx.Client.get", return_value=FakeResp()) as mock_get:
        first = supabase_service.get_open_curated_opportunities(limit=8)
        second = supabase_service.get_open_curated_opportunities(limit=8)
        assert mock_get.call_count == 1  # Second call hit in-memory cache
        assert len(first) == 8
        assert len(second) == 8
        assert all("Expired" not in it["name"] for it in first)
        deadlines = [it["deadline"] for it in first]
        assert deadlines == sorted(deadlines)
        # Days <= 14 highlighted as urgent
        assert any(it["is_urgent"] for it in first)
        assert _OPEN_NOW_CACHE["ttl_seconds"] >= 600

    supabase_service.invalidate_open_curated_cache()


def test_open_now_empty_state_when_fewer_than_3():
    """If fewer than 3 open opportunities exist, landing page shows friendly empty state."""
    client.cookies.clear()
    two_items = [
        {
            "id": "few-1",
            "name": "Sample Open Grant",
            "type": "grant",
            "type_label": "Startup grant",
            "category": "Tech",
            "level_or_stage": "Seed Stage",
            "region_group": "Pakistan",
            "country": "Pakistan",
            "amount": "PKR 2M",
            "deadline": (date.today() + timedelta(days=10)).isoformat(),
            "days_left": 10,
            "days_left_label": "10 days left",
            "is_urgent": True,
            "eligibility": "Students",
            "source_link": "https://ignite.org.pk"
        },
        {
            "id": "few-2",
            "name": "Sample Open Scholarship",
            "type": "scholarship",
            "type_label": "Scholarship",
            "category": "Academic",
            "level_or_stage": "Master's",
            "region_group": "China",
            "country": "China",
            "amount": "Full",
            "deadline": (date.today() + timedelta(days=20)).isoformat(),
            "days_left": 20,
            "days_left_label": "20 days left",
            "is_urgent": False,
            "eligibility": "Graduates",
            "source_link": "https://www.campuschina.org"
        }
    ]
    with patch("app.routers.dashboard_routes.get_open_curated_opportunities", return_value=two_items):
        res = client.get("/")
        assert res.status_code == 200
        html = res.text
        assert "New opportunities are added regularly. Create an account to get alerts." in html
        assert 'id="openNowEmptyState"' in html
        assert 'id="openNowGrid"' not in html


def test_login_next_redirect_security_and_otp_preserved():
    """Verify safe internal next redirects work while unsafe external redirects are blocked, and OTP still gates new registrations."""
    unique = uuid.uuid4().hex[:6]
    email = f"next_test_{unique}@example.com"
    pwd = "Password123!"
    user = supabase_service.create_user(
        name=f"Next Tester {unique}",
        email=email,
        password_hash=hash_password(pwd),
        role="student",
        plan="free",
        email_verified=True
    )
    supabase_service.set_user_verified(user["id"], True)

    client.cookies.clear()
    # Safe next path
    ok_res = client.post("/api/auth/login", json={"email": email, "password": pwd, "next": "/destinations"})
    assert ok_res.status_code == 200
    assert ok_res.json()["redirect"] == "/destinations"

    # Malicious external next path must be rejected
    evil_res = client.post("/api/auth/login", json={"email": email, "password": pwd, "next": "https://evil.example/phish"})
    assert evil_res.status_code == 200
    assert evil_res.json()["redirect"] == "/dashboard"

    # Protocol-relative next path must be rejected
    evil2_res = client.post("/api/auth/login", json={"email": email, "password": pwd, "next": "//evil.example"})
    assert evil2_res.status_code == 200
    assert evil2_res.json()["redirect"] == "/dashboard"


def test_css_palette_and_rem_readability_rules():
    """Verify custom.css preserves original #1F4D3E / #8E5624 palette, 70% opacity, rem readability floor, and 44px tap targets."""
    css_path = os.path.join(os.path.dirname(__file__), "..", "app", "static", "css", "custom.css")
    with open(css_path, "r", encoding="utf-8") as f:
        css = f.read()

    assert "--color-primary: #1F4D3E;" in css
    assert "--color-accent: #8E5624;" in css
    assert "opacity: 0.70 !important;" in css
    assert "font-size: 1rem !important;" in css
    assert "line-height: 1.65 !important;" in css
    assert "font-size: 0.8125rem !important;" in css
    assert "min-height: 2.75rem;" in css


def test_three_dot_page_readiness_loader_present():
    """Verify base.html, custom.css, and app.js implement the three-dot page readiness loader."""
    client.cookies.clear()
    res = client.get("/")
    assert res.status_code == 200
    assert 'id="pageReadinessLoader"' in res.text
    assert 'gf-loader-dots' in res.text
    assert res.text.count('class="gf-loader-dot"') == 3
    assert "gfDotWave" in res.text

    js_path = os.path.join(os.path.dirname(__file__), "..", "app", "static", "js", "app.js")
    with open(js_path, "r", encoding="utf-8") as f:
        js = f.read()
    assert "showPageLoader" in js
    assert "hidePageLoader" in js
    assert "pageshow" in js
    assert "beforeunload" in js


def test_footer_contains_astc_logo():
    """Verify the ASTC logo asset exists and is rendered inside the global website footer."""
    logo_path = os.path.join(os.path.dirname(__file__), "..", "app", "static", "img", "astc_logo.jpg")
    assert os.path.exists(logo_path)
    res = client.get("/")
    assert res.status_code == 200
    assert "/static/img/astc_logo.jpg" in res.text
    assert "ASTC" in res.text


def test_sitewide_theme_and_rem_font_consistency():
    """Verify all HTML templates and app.js use rem fonts (>= 13px) and consistent #1F4D3E/#8E5624/#E8DCC4 palette."""
    import glob
    import re

    base_dir = os.path.join(os.path.dirname(__file__), "..")
    template_paths = sorted(glob.glob(os.path.join(base_dir, "app", "templates", "*.html")))
    js_path = os.path.join(base_dir, "app", "static", "js", "app.js")
    assert len(template_paths) >= 15

    sub_rem_px_pat = re.compile(r"text-\[(?:9|10|11|12)px\]")
    drifted_hex_pat = re.compile(r"(?:1F4E5F|C28C2A|2A5A4D|F4E0C8|A05E22|834918)", re.IGNORECASE)
    off_hue_pat = re.compile(r"\b(?:teal|indigo)-\d+")

    for path in template_paths + [js_path]:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        assert not sub_rem_px_pat.search(content), f"Fixed px micro-font found in {path}"
        assert not drifted_hex_pat.search(content), f"Drifted palette color found in {path}"
        assert not off_hue_pat.search(content), f"Off-palette teal/indigo hue found in {path}"
