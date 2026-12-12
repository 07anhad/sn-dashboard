"""
app.py — Flask server: serves static frontend + REST API
"""
import os, sys, logging, shutil, smtplib, re, random, json, secrets, hmac, html, time, threading, base64, io
import datetime as _dt
from collections import defaultdict, deque
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from logging.handlers import TimedRotatingFileHandler
sys.path.insert(0, os.path.dirname(__file__))


class _WinSafeRotatingHandler(TimedRotatingFileHandler):
    """TimedRotatingFileHandler that works on Windows by copy+truncate instead of rename."""
    def rotate(self, source, dest):
        try:
            shutil.copy2(source, dest)
            with open(source, 'w', encoding='utf-8'):
                pass  # truncate original
        except Exception:
            pass  # never crash the server over a log rotation failure

from flask import Flask, send_from_directory, jsonify, request, session, Response
from flask_cors import CORS
from werkzeug.routing import BaseConverter
from werkzeug.security import generate_password_hash, check_password_hash
from db import query, execute
import member_links

app = Flask(__name__, static_folder=None)
CORS(app)
app.config['MAX_CONTENT_LENGTH'] = 300 * 1024 * 1024  # 300 MB upload limit
app.config.update(
    SESSION_COOKIE_NAME='sn_session',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    # Set SESSION_COOKIE_SECURE=0 only for plain-http local testing.
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', '1') != '0',
    PERMANENT_SESSION_LIFETIME=_dt.timedelta(days=30),
)


class _MemberTokenConverter(BaseConverter):
    regex = member_links.TOKEN_PATTERN

app.url_map.converters['mtoken'] = _MemberTokenConverter

ROOT = os.path.join(os.path.dirname(__file__), '..')

# Mandatory "Form A" text columns — enforced NOT NULL in schema; blanks are stored as 'N/A'
MANDATORY_NA_COLUMNS = [
    'name', 'category', 'gender', 'caste', 'nationality', 'qualification', 'occupation',
    'address_line1', 'city', 'pincode', 'state', 'country', 'mobile1',
    'father_title', 'father_first_name', 'nee_first_name',
]

# ═══════════════════════════════════════════
# Auto-initialise DB schema on startup
# ═══════════════════════════════════════════
def _init_db():
    schema_path = os.path.join(os.path.dirname(__file__), 'schema.sql')
    conn = None
    try:
        with open(schema_path, 'r', encoding='utf-8') as f:
            sql = f.read()
        from db import get_conn
        conn = get_conn()
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        conn.close()
        print('[startup] DB schema initialised OK')
    except Exception as e:
        # Roll back so a failed migration can never leave the DB half-applied.
        if conn is not None:
            try:
                conn.rollback()
                conn.close()
            except Exception:
                pass
        print(f'[startup] *** DB INIT FAILED — schema NOT applied: {e}', flush=True)

_init_db()


def _load_secret_key():
    """SECRET_KEY env var, else a random key stored in the DB so every worker and restart shares it."""
    env_key = os.environ.get('SECRET_KEY', '').strip()
    if env_key:
        return env_key
    try:
        execute(
            "INSERT INTO app_settings (key, value) VALUES ('flask_secret_key', %s) ON CONFLICT (key) DO NOTHING",
            (secrets.token_hex(32),)
        )
        return query("SELECT value FROM app_settings WHERE key='flask_secret_key'", one=True)['value']
    except Exception as e:
        print(f'[startup] *** No SECRET_KEY and DB key unavailable ({e}) — sessions reset on restart', flush=True)
        return secrets.token_hex(32)

app.secret_key = _load_secret_key()

# ═══════════════════════════════════════════
# Email — Gmail SMTP
# Set GMAIL_APP_PASSWORD env var (Gmail App Password for soaminagarbranch@gmail.com)
# ═══════════════════════════════════════════
GMAIL_USER     = 'soaminagarbranch@gmail.com'
GMAIL_PASSWORD = os.environ.get('GMAIL_APP_PASSWORD', '')

if not GMAIL_PASSWORD:
    print('[startup] *** GMAIL_APP_PASSWORD not set — OTP emails will NOT be delivered ***', flush=True)

def send_email(to_addr, subject, html_body):
    """Send an HTML email via Gmail SMTP. Returns True only if it actually left the server."""
    if not to_addr:
        return False
    if not GMAIL_PASSWORD:
        print(f"[EMAIL DEV] Would send to {to_addr}: {subject}", flush=True)
        return False
    try:
        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From']    = f'Soaminagar Branch Delhi <{GMAIL_USER}>'
        msg['To']      = to_addr
        msg.attach(MIMEText(html_body, 'html', 'utf-8'))
        with smtplib.SMTP('smtp.gmail.com', 587, timeout=10) as s:
            s.starttls()
            s.login(GMAIL_USER, GMAIL_PASSWORD)
            s.sendmail(GMAIL_USER, [to_addr], msg.as_string())
        logging.getLogger('audit').info(f"EMAIL_SENT to={to_addr} subject={subject}")
        print(f"[EMAIL] Sent to {to_addr}", flush=True)
        return True
    except Exception as e:
        logging.getLogger('audit').warning(f"EMAIL_FAILED to={to_addr} err={e}")
        logging.getLogger('errors').error(f"EMAIL_FAILED to={to_addr} subject={subject} {type(e).__name__}: {e}")
        print(f"[EMAIL ERROR] to={to_addr} {type(e).__name__}: {e}", flush=True)
        return False

@app.route('/api/test-email')
def test_email():
    """Dev-only: send a test email."""
    send_email(GMAIL_USER, 'Test Email — Satsang Portal', '<h2>It works!</h2><p>Gmail SMTP is configured correctly.</p>')
    return jsonify({'ok': True, 'gmail_password_set': bool(GMAIL_PASSWORD)})

# ═══════════════════════════════════════════
# Audit logger — writes to logs/audit_YYYY-MM-DD.log
# ═══════════════════════════════════════════
_LOG_DIR = os.path.join(ROOT, 'logs')
os.makedirs(_LOG_DIR, exist_ok=True)

_audit_logger = logging.getLogger('audit')
_audit_logger.setLevel(logging.INFO)
_audit_logger.propagate = False
_handler = _WinSafeRotatingHandler(
    os.path.join(_LOG_DIR, 'audit.log'),
    when='midnight', backupCount=90, encoding='utf-8'
)
_handler.suffix = '%Y-%m-%d'
_handler.setFormatter(logging.Formatter('%(asctime)s | %(message)s', datefmt='%Y-%m-%d %H:%M:%S'))
_audit_logger.addHandler(_handler)

def _actor(default='anonymous'):
    """'username(role)' from the server session; the X-User header is only a fallback label."""
    u = session.get('user')
    if u:
        return f"{u.get('username')}({u.get('role')})"
    return request.headers.get('X-User', default) or default


def _client_ip():
    return (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()


def audit(action: str, detail: str = ''):
    """Log a user action."""
    actor = _actor('unknown')
    ip = request.headers.get('X-Forwarded-For', request.remote_addr or 'unknown')
    msg = f"actor={actor} | ip={ip} | action={action}"
    if detail:
        msg += f" | detail={detail}"
    _audit_logger.info(msg)


# ═══════════════════════════════════════════
# Debug logging — logs/requests.log and logs/errors.log
# Every API call and every unhandled exception, for diagnosing live issues.
# ═══════════════════════════════════════════
def _make_logger(name, filename, keep=30):
    lg = logging.getLogger(name)
    lg.setLevel(logging.INFO)
    lg.propagate = False
    h = _WinSafeRotatingHandler(
        os.path.join(_LOG_DIR, filename), when='midnight', backupCount=keep, encoding='utf-8'
    )
    h.suffix = '%Y-%m-%d'
    h.setFormatter(logging.Formatter('%(asctime)s | %(message)s', datefmt='%Y-%m-%d %H:%M:%S'))
    lg.addHandler(h)
    return lg

_req_logger = _make_logger('requests', 'requests.log', keep=14)
_err_logger = _make_logger('errors',   'errors.log',   keep=90)

# Request bodies are logged to help debugging; these keys must never appear.
_SECRET_KEYS = {'password', 'newpassword', 'confirm', 'code', 'token', 'secret', 'photo', 'image'}


def _safe_body():
    """Request JSON with secrets masked, truncated so logs stay readable."""
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return ''
        clean = {k: ('***' if k.lower() in _SECRET_KEYS else v) for k, v in data.items()}
        s = str(clean)
        return s if len(s) <= 600 else s[:600] + '…'
    except Exception:
        return ''


@app.before_request
def _log_request_start():
    request._t0 = _dt.datetime.now()


@app.after_request
def _log_request_end(response):
    try:
        if request.path.startswith('/api/'):
            ms = int((_dt.datetime.now() - getattr(request, '_t0', _dt.datetime.now())).total_seconds() * 1000)
            actor = _actor()
            ip = request.headers.get('X-Forwarded-For', request.remote_addr or '-')
            line = (f"{request.method} {request.full_path.rstrip('?')} -> {response.status_code} "
                    f"| {ms}ms | actor={actor} | ip={ip}")
            body = _safe_body() if request.method in ('POST', 'PUT', 'PATCH') else ''
            if body:
                line += f" | body={body}"
            _req_logger.info(line)
            # Surface failures in the error log too, so it alone tells the story.
            if response.status_code >= 400:
                _err_logger.info(line)
    except Exception:
        pass
    return response


@app.errorhandler(Exception)
def _log_unhandled(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    import traceback
    actor = _actor()
    path = request.path
    if member_links.TOKEN_RE.match(path.lstrip('/')):
        path = '/' + path.lstrip('/')[:4] + '…'  # never log a full login link
    _err_logger.error(
        f"UNHANDLED {request.method} {path} | actor={actor} | "
        f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
    )
    print(f"[ERROR] {request.method} {path} {type(e).__name__}: {e}", flush=True)
    return jsonify({'ok': False, 'error': 'Server error. Please try again or contact the administrator.'}), 500


def _log_startup():
    """One-line record of how the server is configured — first thing to check when live behaviour is odd."""
    from db import DB_CONFIG
    _req_logger.info(
        f"=== SERVER START === db={DB_CONFIG.get('user')}@{DB_CONFIG.get('host')}:"
        f"{DB_CONFIG.get('port')}/{DB_CONFIG.get('dbname')} | "
        f"gmail_configured={bool(GMAIL_PASSWORD)} | sender={GMAIL_USER} | python={sys.version.split()[0]}"
    )

_log_startup()

# ═══════════════════════════════════════════
# BSL (Branch Serial Number) Auto-Assignment
# Series = first digit: 1 Initiated male, 2 Initiated female, 3 Jigyasu,
# 4 Children (Superhumane), 5 Others, 6 Initiated in another branch (attends here)
# ═══════════════════════════════════════════
CATEGORY_OTHERS       = 'Others'
CATEGORY_OTHER_BRANCH = 'Other Branch'


def bsl_series_for(category, gender=None):
    """BSL series digit for a category, or None if it can't be decided (e.g. Initiated, gender unknown)."""
    cat = (category or '').strip().lower()
    if cat == 'initiated':
        g = (gender or '').strip().lower()
        return {'male': '1', 'm': '1', 'female': '2', 'f': '2'}.get(g)
    return {
        'jigyasu': '3', 'superhumane': '4', 'children': '4',
        CATEGORY_OTHERS.lower(): '5', CATEGORY_OTHER_BRANCH.lower(): '6',
    }.get(cat)

def determine_member_category(row):
    """Determine member category based on registration data."""
    # First check if member_type was explicitly selected in the form
    if row.get('member_type'):
        return row['member_type']
    # Fallback: infer from dates if member_type not set
    if row.get('date_of_initiation'):
        return 'Initiated'
    if row.get('date_of_registration_jigyasu'):
        return 'Jigyasu'
    # Default to Jigyasu for new registrations without initiation
    return 'Jigyasu'

def get_next_bsl(category, gender=None):
    """Next free BSL in the series for this category (and gender, for Initiated).
    Returns None when the series can't be determined; raises ValueError when it is full."""
    series = bsl_series_for(category, gender)
    if not series:
        return None
    pattern = f'^{series}[0-9]{{3}}$'
    # Children can sit in either table, so take the max across both to avoid duplicates.
    row = query("""
        SELECT MAX(n) AS max_bsl FROM (
            SELECT CAST(TRIM(bsl) AS INTEGER) AS n FROM member_details      WHERE TRIM(bsl) ~ %s
            UNION ALL
            SELECT CAST(TRIM(bsl) AS INTEGER)      FROM superhumane_details WHERE TRIM(bsl) ~ %s
        ) t
    """, (pattern, pattern), one=True)
    base = int(series) * 1000
    nxt = (row['max_bsl'] + 1) if row and row['max_bsl'] else base
    if nxt > base + 999:
        raise ValueError(f'BSL series {series}xxx is full.')
    return str(nxt)


def _reassign_bsl(uid, before, d):
    """If this edit changes category (or gender, for Initiated), move the member to the next BSL
    of the new series. An admin who typed a BSL explicitly in the same edit keeps it."""
    old_cat, old_gender = (before.get('category') or '').strip(), (before.get('gender') or '').strip()
    new_cat = (d.get('category') or old_cat).strip()
    new_gender = (d.get('gender') or old_gender).strip()
    if new_cat.lower() == old_cat.lower() and new_gender.lower() == old_gender.lower():
        return
    cur = (before.get('bsl') or '').strip()
    if 'bslno' in d and (d.get('bslno') or '').strip() != cur:
        return
    series = bsl_series_for(new_cat, new_gender)
    if not series or (re.fullmatch(r'\d{4}', cur) and cur[0] == series):
        return
    d['bslno'] = get_next_bsl(new_cat, new_gender)
    audit('REASSIGN_BSL', f"uid={uid} {old_cat or '—'}/{old_gender or '—'} -> {new_cat}/{new_gender} "
                          f"bsl={cur or '—'}->{d['bslno']}")

# ═══════════════════════════════════════════
# Static file serving
# ═══════════════════════════════════════════
@app.route('/')
@app.route('/index.html')
def index():
    return send_from_directory(os.path.join(ROOT, 'html'), 'index.html')

@app.route('/dashboard.html')
def dashboard():
    return send_from_directory(os.path.join(ROOT, 'html'), 'dashboard.html')

@app.route('/html/<path:filename>')
def html_files(filename):
    return send_from_directory(os.path.join(ROOT, 'html'), filename)

@app.route('/css/<path:filename>')
def css_files(filename):
    return send_from_directory(os.path.join(ROOT, 'css'), filename)

@app.route('/js/<path:filename>')
def js_files(filename):
    return send_from_directory(os.path.join(ROOT, 'js'), filename)

@app.route('/manifest.json')
def manifest():
    return send_from_directory(ROOT, 'manifest.json', mimetype='application/manifest+json')

@app.route('/sw.js')
def service_worker():
    resp = send_from_directory(ROOT, 'sw.js', mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp

@app.route('/icons/<path:filename>')
def icon_files(filename):
    return send_from_directory(os.path.join(ROOT, 'icons'), filename)

# ═══════════════════════════════════════════
# Personal member links — https://snbranch.org/<token>
# ═══════════════════════════════════════════
_LINK_FAIL_LIMIT  = 20       # failed attempts per IP...
_LINK_FAIL_WINDOW = 600      # ...per 10 minutes (per worker process)
_link_failures    = defaultdict(deque)
_link_fail_lock   = threading.Lock()


def _link_attempts_blocked(ip):
    now = time.monotonic()
    with _link_fail_lock:
        q = _link_failures.get(ip)
        if not q:
            return False
        while q and now - q[0] > _LINK_FAIL_WINDOW:
            q.popleft()
        if not q:
            del _link_failures[ip]
            return False
        return len(q) >= _LINK_FAIL_LIMIT


def _note_link_failure(ip):
    with _link_fail_lock:
        _link_failures[ip].append(time.monotonic())


def _no_store(resp):
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
    resp.headers['X-Frame-Options'] = 'DENY'
    return resp


def _link_message_page(title, message, status, signin_link=True):
    signin = '<a href="/" style="color:#1c1f2e;font-weight:600">Go to sign-in page</a>' if signin_link else ''
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{html.escape(title)} — Soaminagar Branch</title></head>
<body style="font-family:system-ui,sans-serif;background:#f4f6fb;margin:0;padding:60px 20px;text-align:center;color:#1c1f2e">
<div style="max-width:420px;margin:auto;background:#fff;border-radius:12px;padding:32px;box-shadow:0 2px 10px rgba(0,0,0,.06)">
<h2 style="color:#e07b29;margin:0 0 12px">{html.escape(title)}</h2>
<p style="color:#555;line-height:1.6;margin:0 0 20px">{html.escape(message)}</p>
{signin}</div></body></html>"""
    return _no_store(Response(body, status=status, mimetype='text/html'))


@app.route('/signed-out')
def signed_out_page():
    return _link_message_page(
        'Signed out',
        'You have signed out. To open your profile again, tap your personal link.',
        200, signin_link=False
    )


@app.route('/<mtoken:token>')
def member_link_login(token):
    ip = _client_ip()
    if _link_attempts_blocked(ip):
        return _link_message_page('Too many attempts', 'Please wait a few minutes and try again.', 429)

    link = member_links.find_active_link(token)
    if not link:
        _note_link_failure(ip)
        audit('LINK_LOGIN_FAILED', f"token={token[:4]}…")
        return _link_message_page(
            'Link not valid',
            'This link is not valid or has been replaced. Please contact the branch office for your current link.',
            404
        )

    uid = link['member_uid']
    member_links.record_use(link['id'])
    account = query("SELECT id, username, email FROM users WHERE member_id=%s", (uid,), one=True) or {}
    user = {
        'id':         account.get('id'),
        'username':   account.get('username') or uid,
        'name':       link['name'] or uid,
        'role':       'member',   # a link never grants admin, even for designated admins
        'email':      account.get('email') or link.get('email1') or '',
        'member_id':  uid,
        'member_uid': uid,
    }
    _start_session(user, via='link', link_id=link['id'])
    audit('LINK_LOGIN', f"uid={uid} link_id={link['id']}")

    # Serve the dashboard at the link URL itself, so the address bar keeps the personal link.
    # The injected script mirrors the session into storage, which the existing UI reads.
    client_user = {
        'username': user['username'], 'name': user['name'], 'role': 'member', 'email': user['email'],
        'memberId': uid, 'memberUid': uid, 'isDesignatedAdmin': False,
    }
    payload = json.dumps(client_user).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    bootstrap = (
        "<script>(function () {"
        f"var s = JSON.stringify({payload});"
        "try { sessionStorage.removeItem('sn_members_v1'); } catch (e) {}"
        "sessionStorage.setItem('currentUser', s);"
        "localStorage.setItem('currentUser', s);"
        "})();</script>"
        # The link itself is the member's key, so there is nothing to log out of.
        "<style>.logout-btn,.topbar-logout{display:none!important}</style>"
    )
    with open(os.path.join(ROOT, 'html', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    page = page.replace('<head>', '<head>' + bootstrap, 1) if '<head>' in page else bootstrap + page
    return _no_store(Response(page, mimetype='text/html'))

# ═══════════════════════════════════════════
# AUTH API
# ═══════════════════════════════════════════
EMAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]{2,}$')


def _member_uid_for(user):
    """A member's identity is the stored member_id (member_details.uid).

    Never re-derive it from email: 51 families share an inbox, so an email
    lookup can silently resolve to the wrong person.
    """
    if (user or {}).get('role') != 'member':
        return None
    return (user.get('member_id') or None)


# ── Designated admins (server/admins.json) ──────────────────────────────────
_ADMIN_LIST_PATH = os.path.join(os.path.dirname(__file__), 'admins.json')


def _load_admin_list():
    """Read the admin allowlist fresh each call so edits apply without a restart."""
    try:
        with open(_ADMIN_LIST_PATH, encoding='utf-8') as f:
            return json.load(f).get('admins', []) or []
    except FileNotFoundError:
        return []
    except Exception as e:
        logging.getLogger('errors').error(f"admins.json load failed: {type(e).__name__}: {e}")
        return []


def _designated_admin(username, name=None):
    """Return the admins.json entry for this member, or None. Matches by login
    username (Branch ID) first, then by full name."""
    uname = (username or '').strip().lower()
    nm    = (name or '').strip().lower()
    for a in _load_admin_list():
        if uname and str(a.get('username', '')).strip().lower() == uname:
            return a
        if nm and str(a.get('name', '')).strip().lower() == nm:
            return a
    return None


def _caller_username():
    """Login username of the signed-in user (from the server session)."""
    return ((session.get('user') or {}).get('username') or '').strip()


# ── Server-side sessions ────────────────────────────────────────────────────
# The signed, HttpOnly session cookie is the only source of identity.
# localStorage 'currentUser' in the browser is just a display copy.
_ADMIN_ROLES = ('admin', 'superadmin')

# /api endpoints callable without signing in.
_PUBLIC_ENDPOINTS = {
    'login', 'send_otp', 'verify_otp', 'signup', 'signup_verify', 'signup_resend',
    'forgot_send_otp', 'reset_password', 'auth_me', 'auth_logout',
    'validate_reg_link', 'submit_registration',
}
# /api endpoints a member may call (data is scoped to their own UID inside each).
# Anything not listed here or above is admin-only, so new endpoints are safe by default.
_MEMBER_ENDPOINTS = {
    'get_zones', 'get_member_types', 'get_members', 'get_announcements', 'get_esatsang',
    'dashboard_stats', 'all_superhumane', 'get_reg_links', 'my_children', 'update_my_child',
    'get_member_photo', 'set_member_photo', 'delete_member_photo',
    'change_password', 'claim_member',
}


def _start_session(user, via, link_id=None):
    session.clear()
    session.permanent = True
    session['user'] = {
        'id':                  user.get('id'),
        'username':            user.get('username'),
        'name':                user.get('name'),
        'role':                user.get('role'),
        'email':               user.get('email'),
        'member_id':           user.get('member_id'),
        'member_uid':          user.get('member_uid'),
        'is_designated_admin': bool(user.get('is_designated_admin')),
        'via':                 via,
        'link_id':             link_id,
    }


def _is_admin_session():
    return (session.get('user') or {}).get('role') in _ADMIN_ROLES


def _session_member_uid():
    """The signed-in member's UID. Password accounts are re-read so a fresh claim applies at once."""
    u = session.get('user') or {}
    if u.get('via') == 'link' or not u.get('id'):
        return u.get('member_uid')
    row = query("SELECT member_id FROM users WHERE id=%s", (u['id'],), one=True)
    return (row or {}).get('member_id')


def _session_still_valid(u):
    """Revoked links and deleted accounts lose access on their very next request."""
    if u.get('via') == 'link':
        return member_links.is_link_active(u.get('link_id'), u.get('member_uid'))
    return bool(u.get('id')) and bool(query("SELECT 1 FROM users WHERE id=%s", (u['id'],), one=True))


@app.before_request
def _require_session():
    if not request.path.startswith('/api/') or request.method == 'OPTIONS':
        return None
    if request.endpoint in _PUBLIC_ENDPOINTS:
        return None
    user = session.get('user')
    if not user or not _session_still_valid(user):
        session.clear()
        return jsonify({'ok': False, 'error': 'Please sign in again.'}), 401
    if user.get('role') in _ADMIN_ROLES:
        return None
    if request.endpoint in _MEMBER_ENDPOINTS:
        return None
    if request.endpoint == 'update_member' and request.path.endswith('/self'):
        return None
    audit('ACCESS_DENIED', f"endpoint={request.endpoint} path={request.path}")
    return jsonify({'ok': False, 'error': 'You do not have permission to do that.'}), 403


@app.route('/api/auth/me')
def auth_me():
    u = session.get('user')
    if not u or not _session_still_valid(u):
        session.clear()
        return jsonify({'ok': False, 'error': 'Not signed in.'}), 401
    out = {k: u.get(k) for k in ('username', 'name', 'role', 'email', 'member_id',
                                 'member_uid', 'is_designated_admin', 'via')}
    if u.get('role') == 'member':
        out['member_id'] = out['member_uid'] = _session_member_uid()
    return jsonify({'ok': True, 'user': out})


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    if session.get('user'):
        audit('LOGOUT')
    session.clear()
    return jsonify({'ok': True})


# ── Passwords ───────────────────────────────────────────────────────────────
_HASH_PREFIXES = ('pbkdf2:', 'scrypt:')


def _hash_password(password):
    return generate_password_hash(password, method='pbkdf2:sha256')


def _password_matches(user_row, password):
    """Check a password; legacy plain-text passwords are upgraded to a hash on first success."""
    stored = user_row.get('password') or ''
    if not stored or not password:
        return False
    if stored.startswith(_HASH_PREFIXES):
        return check_password_hash(stored, password)
    if not hmac.compare_digest(stored.encode('utf-8'), password.encode('utf-8')):
        return False
    execute("UPDATE users SET password=%s WHERE id=%s", (_hash_password(password), user_row['id']))
    return True


def _authenticate(identifier, password, role):
    """User row for (username or email, password, role) — same matching rules as before hashing."""
    if not identifier or not password:
        return None
    roles = list(_ADMIN_ROLES) if role == 'admin' else [role]
    rows = query(
        "SELECT id,username,name,role,email,member_id,password FROM users "
        "WHERE (username=%s OR email=%s) AND role = ANY(%s) ORDER BY id",
        (identifier, identifier, roles)
    )
    # Families share an email, so several rows can match; the password picks the account.
    for row in rows:
        if _password_matches(row, password):
            row.pop('password', None)
            return row
    return None


def _mask_email(email):
    email = (email or '').strip()
    if '@' not in email:
        return email
    local, _, domain = email.partition('@')
    return (local[:2] if len(local) > 2 else local) + '***@' + domain


def _resolve_member_uid(identifier):
    """Map a UID or Branch ID (BSL) typed by a member to exactly one member uid.

    Returns (uid, error). Ambiguous Branch IDs are rejected rather than guessed.
    """
    ident = (identifier or '').strip()
    if not ident:
        return None, 'Please enter your UID or Branch ID.'

    row = query("SELECT uid FROM member_details WHERE UPPER(TRIM(uid))=%s", (ident.upper(),), one=True)
    if row:
        return row['uid'], None

    rows = query("SELECT uid, name FROM member_details WHERE TRIM(bsl)=%s", (ident,))
    if not rows:
        return None, 'No member found with that UID or Branch ID. Please check your records.'
    if len(rows) > 1:
        return None, 'That Branch ID matches more than one member. Please enter your UID instead.'
    return rows[0]['uid'], None


def _claim_conflict(member_uid):
    """True if another account has already claimed this member."""
    return bool(query("SELECT 1 FROM users WHERE member_id=%s", (member_uid,), one=True))


def _purge_expired_signups():
    execute("DELETE FROM pending_signups WHERE expires_at < NOW()")


def _record_otp(email, code, purpose, user_id=None):
    """Mirror a signup code into otp_tokens so every code issued is auditable.
    Signup has no user row yet, so user_id is filled in on verification."""
    execute(
        "INSERT INTO otp_tokens (user_id, email, code, purpose, expires_at) "
        "VALUES (%s, %s, %s, %s, NOW() + INTERVAL '30 minutes')",
        (user_id, email, code, purpose)
    )


def _consume_otp(email, code, user_id):
    execute(
        "UPDATE otp_tokens SET used=TRUE, user_id=COALESCE(user_id, %s) "
        "WHERE LOWER(email)=LOWER(%s) AND code=%s AND used=FALSE",
        (user_id, email, code)
    )


@app.route('/api/auth/login', methods=['POST'])
def login():
    data = request.json or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    role = (data.get('role') or '').strip()

    # 'admin' toggle on login page covers both admin and superadmin
    user = _authenticate(username, password, role)
    if user:
        user_dict = dict(user)
        user_dict['member_uid'] = _member_uid_for(user_dict)
        # A member listed in admins.json is elevated to admin for this session.
        if user_dict['role'] == 'member':
            da = _designated_admin(user_dict['username'], user_dict['name'])
            if da:
                user_dict['role'] = 'admin'
                user_dict['is_designated_admin'] = True
                audit('DESIGNATED_ADMIN_LOGIN', f"username={username} name={user_dict['name']}")
        _start_session(user_dict, via='password')
        audit('LOGIN_SUCCESS', f"username={username} role={user_dict['role']} member_uid={user_dict.get('member_uid')}")
        return jsonify({'ok': True, 'user': user_dict})
    audit('LOGIN_FAILED', f"username={username} attempted_role={role}")
    return jsonify({'ok': False, 'error': 'Invalid credentials'}), 401

# ── OTP email helper (uses shared send_email / Gmail) ────────────────────────
def _send_otp_email(to_email, code):
    """Returns True only if the message was actually accepted by the SMTP server."""
    if not GMAIL_PASSWORD:
        # Dev mode: no App Password set — print code to console for local testing
        print(f"[OTP DEV] Code for {to_email}: {code}", flush=True)
        return True
    return send_email(
        to_addr   = to_email,
        subject   = f'{code} — Your Soaminagar Branch login code',
        html_body = f"""
    <div style="font-family:sans-serif;max-width:480px;margin:auto;padding:32px;background:#f4f6fb;border-radius:12px">
      <h2 style="color:#e07b29;margin:0 0 8px">Soaminagar Branch Delhi</h2>
      <p style="color:#444;margin:0 0 24px">Your one-time login code:</p>
      <div style="font-size:2.5rem;font-weight:700;letter-spacing:12px;color:#1c1f2e;text-align:center;
                  background:#fff;border-radius:8px;padding:20px 0;margin-bottom:24px">{code}</div>
      <p style="color:#777;font-size:0.85rem;margin:0">This code expires in 10 minutes.<br>
      If you did not request this, please ignore this email.</p>
    </div>"""
    )

@app.route('/api/auth/send-otp', methods=['POST'])
def send_otp():
    data     = request.json or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    role     = (data.get('role') or '').strip()

    # Validate credentials first (same logic as login)
    user = _authenticate(username, password, role)

    if not user:
        return jsonify({'ok': False, 'error': 'Invalid credentials.'}), 401

    email = (user.get('email') or '').strip()
    if not email:
        return jsonify({'ok': False, 'error': 'No email address linked to this account. Contact an administrator.'}), 400

    # Throttle: at most one code per account per 30s, and 5 per hour.
    recent = query(
        "SELECT count(*) AS c FROM otp_tokens WHERE user_id=%s AND created_at > NOW() - INTERVAL '30 seconds'",
        (user['id'],), one=True
    )['c']
    if recent:
        return jsonify({'ok': False, 'error': 'A code was just sent. Please wait a few seconds before trying again.'}), 429
    hourly = query(
        "SELECT count(*) AS c FROM otp_tokens WHERE user_id=%s AND created_at > NOW() - INTERVAL '1 hour'",
        (user['id'],), one=True
    )['c']
    if hourly >= 5:
        return jsonify({'ok': False, 'error': 'Too many codes requested. Please try again in an hour.'}), 429

    # Scope to this account, not the email — families share inboxes.
    execute("UPDATE otp_tokens SET used=TRUE WHERE user_id=%s AND used=FALSE", (user['id'],))

    code = str(random.randint(100000, 999999))
    execute(
        "INSERT INTO otp_tokens (user_id, email, code, purpose, expires_at) VALUES (%s, %s, %s, 'login', NOW() + INTERVAL '10 minutes')",
        (user['id'], email, code)
    )

    if not _send_otp_email(email, code):
        audit('OTP_SEND_FAILED', f"username={username}")
        return jsonify({'ok': False, 'error': 'We could not send the code to your email. Please check the address or try again shortly.'}), 502

    masked = _mask_email(email)
    audit('OTP_SENT', f"username={username} email={masked}")
    return jsonify({'ok': True, 'maskedEmail': masked, 'email': email})

@app.route('/api/auth/verify-otp', methods=['POST'])
def verify_otp():
    data     = request.json or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    role     = (data.get('role') or '').strip()
    code     = (data.get('code') or '').strip()

    # Re-validate credentials
    user = _authenticate(username, password, role)

    if not user:
        return jsonify({'ok': False, 'error': 'Invalid credentials.'}), 401

    token = query(
        "SELECT id FROM otp_tokens WHERE user_id=%s AND code=%s AND used=FALSE AND expires_at > NOW() "
        "ORDER BY created_at DESC LIMIT 1",
        (user['id'], code), one=True
    )
    if not token:
        return jsonify({'ok': False, 'error': 'Invalid or expired code. Please try again.'}), 401

    # Mark token used
    execute("UPDATE otp_tokens SET used=TRUE WHERE id=%s", (token['id'],))

    user_dict = dict(user)
    user_dict['member_uid'] = _member_uid_for(user_dict)

    _start_session(user_dict, via='otp')
    audit('OTP_LOGIN_SUCCESS', f"username={username} role={user_dict['role']}")
    return jsonify({'ok': True, 'user': user_dict})

@app.route('/api/auth/signup', methods=['POST'])
def signup():
    """Stage a signup and email a code. No account exists until the code is verified,
    so a mistyped email leaves no orphan row and never occupies a username."""
    data       = request.json or {}
    name       = (data.get('name') or '').strip()
    username   = (data.get('username') or '').strip().lower()
    email      = (data.get('email') or '').strip().lower()
    password   = data.get('password') or ''
    identifier = (data.get('memberIdentifier') or '').strip()

    if not name or not username or not email or len(password) < 6:
        return jsonify({'ok': False, 'error': 'All fields required. Password min 6 chars.'}), 400
    if not EMAIL_RE.match(email):
        return jsonify({'ok': False, 'error': 'That email address does not look valid. Please check it.'}), 400

    _purge_expired_signups()

    if query("SELECT 1 FROM users WHERE LOWER(username)=%s", (username,), one=True):
        return jsonify({'ok': False, 'error': 'That username is already taken. Please choose another.'}), 409

    member_uid, err = _resolve_member_uid(identifier)
    if err:
        return jsonify({'ok': False, 'error': err}), 400
    if _claim_conflict(member_uid):
        return jsonify({'ok': False, 'error': 'An account already exists for this member. Please sign in or use "Forgot Password".'}), 409

    code = str(random.randint(100000, 999999))
    # One pending signup per username — a retry replaces the previous attempt.
    execute("DELETE FROM pending_signups WHERE LOWER(username)=%s", (username,))
    execute(
        "INSERT INTO pending_signups (username,password,name,email,member_uid,code,expires_at) "
        "VALUES (%s,%s,%s,%s,%s,%s, NOW() + INTERVAL '30 minutes')",
        (username, _hash_password(password), name, email, member_uid, code)
    )

    if not _send_otp_email(email, code):
        execute("DELETE FROM pending_signups WHERE LOWER(username)=%s", (username,))
        audit('SIGNUP_EMAIL_FAILED', f"username={username} email={_mask_email(email)}")
        return jsonify({'ok': False, 'error': 'We could not send the code to that email address. Please check it and try again.'}), 502

    _record_otp(email, code, purpose='signup')
    audit('SIGNUP_PENDING', f"username={username} email={_mask_email(email)} member_uid={member_uid}")
    return jsonify({'ok': True, 'email': email}), 202


@app.route('/api/auth/signup/verify', methods=['POST'])
def signup_verify():
    """Confirm the emailed code and only then create the real account."""
    data     = request.json or {}
    username = (data.get('username') or '').strip().lower()
    code     = (data.get('code') or '').strip()

    _purge_expired_signups()
    pending = query(
        "SELECT * FROM pending_signups WHERE LOWER(username)=%s AND expires_at > NOW() "
        "ORDER BY created_at DESC LIMIT 1",
        (username,), one=True
    )
    if not pending:
        return jsonify({'ok': False, 'error': 'This signup has expired. Please start again.'}), 410
    if code != pending['code']:
        return jsonify({'ok': False, 'error': 'Invalid code. Please check your email and try again.'}), 401

    # Re-check at commit time — someone may have taken these in the meantime.
    if query("SELECT 1 FROM users WHERE LOWER(username)=%s", (username,), one=True):
        return jsonify({'ok': False, 'error': 'That username was just taken. Please start again with a different one.'}), 409
    if pending['member_uid'] and _claim_conflict(pending['member_uid']):
        return jsonify({'ok': False, 'error': 'An account already exists for this member.'}), 409

    user = execute(
        "INSERT INTO users (username,password,role,name,email,member_id) VALUES (%s,%s,'member',%s,%s,%s) "
        "RETURNING id,username,name,role,email,member_id",
        (pending['username'], pending['password'], pending['name'], pending['email'], pending['member_uid']),
        returning=True
    )
    execute("DELETE FROM pending_signups WHERE LOWER(username)=%s", (username,))
    _consume_otp(pending['email'], code, user['id'])

    user_dict = dict(user)
    user_dict['member_uid'] = _member_uid_for(user_dict)
    _start_session(user_dict, via='signup')
    audit('SIGNUP_VERIFIED', f"new_user={username} member_uid={pending['member_uid']}")
    return jsonify({'ok': True, 'user': user_dict}), 201


@app.route('/api/auth/signup/resend', methods=['POST'])
def signup_resend():
    """Resend the signup code, optionally to a corrected email address."""
    data      = request.json or {}
    username  = (data.get('username') or '').strip().lower()
    new_email = (data.get('email') or '').strip().lower()

    _purge_expired_signups()
    pending = query(
        "SELECT * FROM pending_signups WHERE LOWER(username)=%s AND expires_at > NOW() "
        "ORDER BY created_at DESC LIMIT 1",
        (username,), one=True
    )
    if not pending:
        return jsonify({'ok': False, 'error': 'This signup has expired. Please start again.'}), 410

    email = new_email or pending['email']
    if not EMAIL_RE.match(email):
        return jsonify({'ok': False, 'error': 'That email address does not look valid. Please check it.'}), 400

    code = str(random.randint(100000, 999999))
    execute(
        "UPDATE pending_signups SET email=%s, code=%s, expires_at = NOW() + INTERVAL '30 minutes' WHERE id=%s",
        (email, code, pending['id'])
    )

    if not _send_otp_email(email, code):
        audit('SIGNUP_RESEND_FAILED', f"username={username} email={_mask_email(email)}")
        return jsonify({'ok': False, 'error': 'We could not send the code to that email address. Please check it and try again.'}), 502

    _record_otp(email, code, purpose='signup-resend')
    audit('SIGNUP_RESENT', f"username={username} email={_mask_email(email)}")
    return jsonify({'ok': True, 'email': email})

@app.route('/api/auth/claim-member', methods=['POST'])
def claim_member():
    """Let a signed-in member whose account predates the UID link claim their
    record once, by UID or Branch ID. Never guesses."""
    data       = request.json or {}
    username   = (data.get('username') or '').strip().lower()
    password   = data.get('password') or ''
    identifier = (data.get('memberIdentifier') or '').strip()

    me = session.get('user') or {}
    if username != (me.get('username') or '').strip().lower():
        return jsonify({'ok': False, 'error': 'Invalid credentials.'}), 401
    user = query(
        "SELECT id, username, name, role, email, member_id, password FROM users "
        "WHERE LOWER(username)=%s AND role='member'",
        (username,), one=True
    )
    if not user or not _password_matches(user, password):
        return jsonify({'ok': False, 'error': 'Invalid credentials.'}), 401
    user.pop('password', None)
    if user['member_id']:
        return jsonify({'ok': False, 'error': 'Your account is already linked to a member record.'}), 409

    member_uid, err = _resolve_member_uid(identifier)
    if err:
        return jsonify({'ok': False, 'error': err}), 400
    if _claim_conflict(member_uid):
        audit('CLAIM_DENIED', f"username={username} uid={member_uid} reason=already_claimed")
        return jsonify({'ok': False, 'error': 'That member record is already linked to another account. Please contact an administrator.'}), 409

    execute("UPDATE users SET member_id=%s WHERE id=%s", (member_uid, user['id']))
    session['user'] = {**me, 'member_id': member_uid, 'member_uid': member_uid}
    audit('CLAIM_MEMBER', f"username={username} uid={member_uid}")

    user_dict = dict(user)
    user_dict['member_id']  = member_uid
    user_dict['member_uid'] = member_uid
    return jsonify({'ok': True, 'user': user_dict})


@app.route('/api/auth/reset-password', methods=['POST'])
def reset_password():
    data = request.json or {}
    username    = (data.get('username') or '').strip().lower()
    new_password = data.get('newPassword') or ''
    code        = (data.get('code') or '').strip()

    if len(new_password) < 6:
        return jsonify({'ok': False, 'error': 'Password min 6 chars.'}), 400

    user = query("SELECT id, email FROM users WHERE username=%s", (username,), one=True)
    if not user:
        return jsonify({'ok': False, 'error': 'Username not found.'}), 404

    # If code provided, verify OTP
    if code:
        email = (user.get('email') or '').strip()
        if not email:
            return jsonify({'ok': False, 'error': 'No email linked to this account.'}), 400
        token = query(
            "SELECT id FROM otp_tokens WHERE user_id=%s AND code=%s AND used=FALSE AND expires_at > NOW() ORDER BY created_at DESC LIMIT 1",
            (user['id'], code), one=True
        )
        if not token:
            return jsonify({'ok': False, 'error': 'Invalid or expired code.'}), 401
        execute("UPDATE otp_tokens SET used=TRUE WHERE id=%s", (token['id'],))
    elif not _is_admin_session():
        # Without an emailed code only a signed-in admin may reset someone's password.
        return jsonify({'ok': False, 'error': 'Verification code is required.'}), 400

    execute("UPDATE users SET password=%s WHERE username=%s", (_hash_password(new_password), username))
    audit('RESET_PASSWORD', f"target_user={username}")
    return jsonify({'ok': True})

@app.route('/api/auth/forgot-send-otp', methods=['POST'])
def forgot_send_otp():
    import random
    data     = request.json or {}
    username = (data.get('username') or '').strip().lower()

    user = query("SELECT id, email FROM users WHERE username=%s", (username,), one=True)
    if not user:
        return jsonify({'ok': False, 'error': 'Username not found.'}), 404

    email = (user.get('email') or '').strip()
    if not email:
        return jsonify({'ok': False, 'error': 'No email address linked to this account. Contact an administrator.'}), 400

    execute("UPDATE otp_tokens SET used=TRUE WHERE user_id=%s AND used=FALSE", (user['id'],))
    code = str(random.randint(100000, 999999))
    execute(
        "INSERT INTO otp_tokens (user_id, email, code, purpose, expires_at) VALUES (%s, %s, %s, 'forgot', NOW() + INTERVAL '10 minutes')",
        (user['id'], email, code)
    )

    if not _send_otp_email(email, code):
        audit('FORGOT_OTP_FAILED', f"username={username}")
        return jsonify({'ok': False, 'error': 'We could not send the code to your email. Please try again shortly.'}), 502

    masked = _mask_email(email)
    audit('FORGOT_OTP_SENT', f"username={username} email={masked}")
    return jsonify({'ok': True, 'maskedEmail': masked, 'email': email})

# ═══════════════════════════════════════════
# ZONES API
# ═══════════════════════════════════════════
@app.route('/api/zones')
def get_zones():
    return jsonify(query("SELECT * FROM zones ORDER BY id"))

@app.route('/api/zones', methods=['POST'])
def add_zone():
    d = request.json
    row = execute(
        "INSERT INTO zones (name,code,active,member_count,incharge,phone) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (d['name'], d['code'], d.get('active', True), d.get('member_count', 0), d.get('incharge',''), d.get('phone','')),
        returning=True
    )
    audit('ADD_ZONE', f"name={d['name']} code={d['code']}")
    return jsonify(row), 201

@app.route('/api/zones/<int:id>', methods=['PUT'])
def update_zone(id):
    d = request.json
    execute(
        "UPDATE zones SET name=%s,code=%s,active=%s,member_count=%s,incharge=%s,phone=%s WHERE id=%s",
        (d['name'], d['code'], d.get('active', True), d.get('member_count', 0), d.get('incharge',''), d.get('phone',''), id)
    )
    audit('EDIT_ZONE', f"id={id} name={d['name']}")
    return jsonify({'ok': True})

@app.route('/api/zones/<int:id>', methods=['DELETE'])
def delete_zone(id):
    execute("DELETE FROM zones WHERE id=%s", (id,))
    audit('DELETE_ZONE', f"id={id}")
    return jsonify({'ok': True})

# ═══════════════════════════════════════════
# BRANCHES API
# ═══════════════════════════════════════════
# ═══════════════════════════════════════════
# MEMBERS API
# ═══════════════════════════════════════════
@app.route('/api/members')
def get_members():
    if not _is_admin_session():
        # Members only ever receive their own record (the member UI looks it up by UID).
        own = _session_member_uid()
        rows = query("SELECT * FROM member_details WHERE uid=%s", (own,)) if own else []
        return jsonify({'members': rows, 'total': len(rows), 'page': 1, 'limit': len(rows)})

    search = (request.args.get('q') or '').strip()
    page   = max(1, int(request.args.get('page', 1)))
    limit  = min(10000, int(request.args.get('limit', 5000)))
    offset = (page - 1) * limit

    if search:  
        like = f'%{search}%'
        rows = query(
            """SELECT * FROM member_details
               WHERE name ILIKE %s OR uid ILIKE %s OR mobile1 ILIKE %s OR bsl ILIKE %s
               ORDER BY name LIMIT %s OFFSET %s""",
            (like, like, like, like, limit, offset)
        )
        total = query(
            """SELECT count(*) as c FROM member_details
               WHERE name ILIKE %s OR uid ILIKE %s OR mobile1 ILIKE %s OR bsl ILIKE %s""",
            (like, like, like, like), one=True
        )['c']
    else:
        rows  = query("SELECT * FROM member_details ORDER BY name LIMIT %s OFFSET %s", (limit, offset))
        total = query("SELECT count(*) as c FROM member_details", one=True)['c']

    return jsonify({'members': rows, 'total': total, 'page': page, 'limit': limit})

@app.route('/api/member-types')
def get_member_types():
    rows = query("SELECT name FROM member_types ORDER BY id")
    return jsonify([r['name'] for r in rows])

@app.route('/api/members/edit-log')
def get_member_edit_log():
    limit = min(int(request.args.get('limit', 200)), 500)
    rows  = query(
        "SELECT id, member_uid, member_name, edited_by, edited_at, fields_changed, record_type "
        "FROM member_edit_log ORDER BY edited_at DESC LIMIT %s",
        (limit,)
    )
    return jsonify([{**dict(r), 'edited_at': str(r['edited_at'])} for r in rows])

@app.route('/api/members/admin-edit-log')
def get_admin_edit_log():
    limit = min(int(request.args.get('limit', 300)), 1000)
    rows  = query(
        "SELECT id, member_uid, member_name, admin_username, admin_name, fields_changed, edited_at "
        "FROM admin_edit_log ORDER BY edited_at DESC LIMIT %s",
        (limit,)
    )
    return jsonify([{**dict(r), 'edited_at': str(r['edited_at'])} for r in rows])

@app.route('/api/members', methods=['POST'])
def add_member():
    import psycopg2
    d = request.json
    uid = (d.get('uid') or '').strip()
    if not uid:
        return jsonify({'ok': False, 'error': 'UID is required.'}), 400
    na = lambda v: (str(v).strip() or 'N/A') if v is not None else 'N/A'
    try:
        execute(
            """INSERT INTO member_details
               (uid, bsl, name, mobile1, email1, city, state, record_status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (uid, d.get('bslno',''), na(d.get('name')), na(d.get('mobile')),
             d.get('email',''), na(d.get('city')), na(d.get('state')),
             d.get('status','Activated'))
        )
        audit('ADD_MEMBER', f"uid={uid} name={d.get('name','')}")
        return jsonify({'ok': True, 'uid': uid}), 201
    except psycopg2.errors.UniqueViolation:
        return jsonify({'ok': False, 'error': f"A member with UID '{uid}' already exists."}), 409
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

# (payload key, db column, kind). kind 'date' → blank becomes NULL.
MEMBER_COLUMN_MAP = [
    ('name','name','text'), ('bslno','bsl','text'), ('category','category','text'),
    ('gender','gender','text'), ('maritalStatus','marital_status','text'),
    ('previousBranch','previous_branch','text'), ('status','record_status','text'),
    ('dateOfInitiation','date_of_initiation','date'), ('dateOfBirth','date_of_birth','date'),
    ('dateOfRegistration','date_of_registration_jigyasu','date'),
    ('dateOfFirstInitiation','date_of_first_initiation','date'),
    ('dateOfSecondInitiation','date_of_second_initiation','date'),
    ('bloodGroup','blood_group','text'), ('caste','caste','text'), ('nationality','nationality','text'),
    ('ashram','ashram','text'), ('snExt','sn_ext','text'), ('branchIdCard','branch_id_card_received','text'),
    ('mobile','mobile1','text'), ('mobile2','mobile2','text'), ('landline','landline','text'),
    ('officePhone','office_phone','text'), ('email','email1','text'), ('email2','email2','text'),
    ('addressLine1','address_line1','text'), ('addressLine2','address_line2','text'),
    ('addressLine3','address_line3','text'), ('city','city','text'), ('pincode','pincode','text'),
    ('state','state','text'), ('country','country','text'), ('qualification','qualification','text'),
    ('occupation','occupation','text'), ('designation','designation','text'),
    ('organization','organization','text'), ('profession','profession','text'),
    ('professionCode','profession_code','text'), ('commGridCode','communication_grid_code','text'),
    ('mahila','mahila_association_member','text'), ('youth','youth_member','text'),
    ('assocYouth','associate_youth_member','text'), ('jrPreInit','junior_pre_initiate_member','text'),
    ('srPreInit','senior_pre_initiate_member','text'), ('crc','crc_member','text'),
    ('cca','cca_member','text'), ('santSu','sant_su_member','text'),
    ('neeFirst','nee_first_name','text'), ('neeMiddle','nee_middle_name','text'), ('neeLast','nee_last_name','text'),
    ('fatherTitle','father_title','text'), ('fatherFirstName','father_first_name','text'),
    ('fatherMiddleName','father_middle_name','text'), ('fatherLastName','father_last_name','text'),
    ('fatherBranch','father_branch','text'), ('fatherBslno','father_bslno','text'),
    ('fatherUid','father_uid','text'), ('fatherDoi','father_doi','date'), ('fatherPhone','father_phone','text'),
    ('fatherCity','father_city','text'), ('fatherState','father_state','text'), ('fatherCountry','father_country','text'),
    ('motherTitle','mother_title','text'), ('motherFirstName','mother_first_name','text'),
    ('motherMiddleName','mother_middle_name','text'), ('motherLastName','mother_last_name','text'),
    ('motherBranch','mother_branch','text'), ('motherBslno','mother_bslno','text'),
    ('motherUid','mother_uid','text'), ('motherDoi','mother_doi','date'), ('motherPhone','mother_phone','text'),
    ('motherCity','mother_city','text'), ('motherState','mother_state','text'), ('motherCountry','mother_country','text'),
    ('spouseTitle','spouse_title','text'), ('spouseFirstName','spouse_first_name','text'),
    ('spouseMiddleName','spouse_middle_name','text'), ('spouseLastName','spouse_last_name','text'),
    ('spouseBranch','spouse_branch','text'), ('spouseBslno','spouse_bslno','text'),
    ('spouseUid','spouse_uid','text'), ('spouseDoi','spouse_doi','date'), ('spousePhone','spouse_phone','text'),
    ('spouseCity','spouse_city','text'), ('spouseState','spouse_state','text'), ('spouseCountry','spouse_country','text'),
    ('ref1Name','ref1_name','text'), ('ref1Address','ref1_address','text'), ('ref1Email','ref1_email','text'),
    ('ref1Phone','ref1_phone','text'), ('ref1Branch','ref1_branch','text'), ('ref1Relation','ref1_relation','text'),
    ('ref2Name','ref2_name','text'), ('ref2Address','ref2_address','text'), ('ref2Email','ref2_email','text'),
    ('ref2Phone','ref2_phone','text'), ('ref2Branch','ref2_branch','text'), ('ref2Relation','ref2_relation','text'),
    ('dorYouth','dor_youth','date'), ('dateOfInitiationNew','date_of_initiation_new','date'),
    ('dateTransferIn','date_transfer_in','date'), ('transferFromBranch','transfer_from_branch','text'),
    ('dateTransferOut','date_transfer_out','date'), ('transferToBranch','transfer_to_branch','text'),
    ('dateOfExpire','date_of_expire','date'), ('sevaInterests','seva_interests','text'),
]

# Payload keys a member can never change on their own profile (shown frozen or hidden in the UI).
SELF_EDIT_LOCKED_KEYS = {
    'uid', 'name', 'gender', 'category', 'status', 'dateOfBirth', 'dateOfInitiation',
    'dateOfFirstInitiation', 'dateOfSecondInitiation', 'bslno', 'commGridCode',
    'dorYouth', 'dateOfInitiationNew', 'dateTransferIn', 'transferFromBranch',
    'dateTransferOut', 'transferToBranch', 'dateOfExpire',
}


def _apply_member_update(uid, d):
    """Partial update: only columns whose payload key is PRESENT are written.
    Fields the frontend omits (hidden/removed) are left untouched in the DB."""
    sets, vals = [], []
    for pk, col, kind in MEMBER_COLUMN_MAP:
        if pk not in d:
            continue
        v = d.get(pk)
        if kind == 'date':
            v = v or None
        elif col in MANDATORY_NA_COLUMNS:
            v = (str(v).strip() or 'N/A') if v is not None else 'N/A'
        sets.append(f"{col}=%s")
        vals.append(v)
    if not sets:
        return
    vals.append(uid)
    execute(f"UPDATE member_details SET {', '.join(sets)} WHERE uid=%s", tuple(vals))


@app.route('/api/members/<uid>', methods=['PUT'])
@app.route('/api/members/<uid>/self', methods=['PUT'])
def update_member(uid):
    import re
    d = request.json or {}
    is_self_edit = request.path.endswith('/self')

    if is_self_edit:
        # Verify the caller actually owns this uid (identity comes from the server session).
        caller_username = _caller_username()
        caller_uid = (_session_member_uid() or '').strip()
        if not caller_uid:
            audit('SELF_EDIT_DENIED', f"uid={uid} caller={caller_username} reason=account_not_linked")
            return jsonify({'ok': False, 'error': 'Your account is not linked to a member record yet. Please contact an administrator.'}), 403
        if caller_uid != uid.strip():
            audit('SELF_EDIT_DENIED', f"uid={uid} caller={caller_username} caller_uid={caller_uid} reason=uid_mismatch")
            return jsonify({'ok': False, 'error': 'Unauthorized: you can only edit your own profile'}), 403
        if not (query("SELECT photo_file FROM member_details WHERE uid=%s", (uid,), one=True) or {}).get('photo_file'):
            return jsonify({'ok': False, 'error': 'Photo is required. Please upload your photo.'}), 400

        # Fetch current values BEFORE the update so we can diff them.
        # (payload key, member_details column, human label) — covers every editable field.
        field_defs = [
            ('name', 'name', 'Name'),
            ('category', 'category', 'Category'),
            ('gender', 'gender', 'Gender'),
            ('maritalStatus', 'marital_status', 'Marital Status'),
            ('previousBranch', 'previous_branch', 'Previous Branch'),
            ('bslno', 'bsl', 'BSL (Branch Serial Number)'),
            ('status', 'record_status', 'Record Status'),
            ('dateOfInitiation', 'date_of_initiation', 'Date of Initiation'),
            ('dateOfBirth', 'date_of_birth', 'Date of Birth'),
            ('dateOfRegistration', 'date_of_registration_jigyasu', 'Date of Jigyasu'),
            ('dateOfFirstInitiation', 'date_of_first_initiation', 'Date of 1st Initiation'),
            ('dateOfSecondInitiation', 'date_of_second_initiation', 'Date of 2nd Initiation'),
            ('bloodGroup', 'blood_group', 'Blood Group'),
            ('caste', 'caste', 'Caste'),
            ('nationality', 'nationality', 'Nationality'),
            ('ashram', 'ashram', 'Ashram'),
            ('snExt', 'sn_ext', 'SN/EXT'),
            ('branchIdCard', 'branch_id_card_received', 'Branch ID Card'),
            ('mobile', 'mobile1', 'Mobile 1'),
            ('mobile2', 'mobile2', 'Mobile 2'),
            ('landline', 'landline', 'Landline'),
            ('officePhone', 'office_phone', 'Office Phone'),
            ('email', 'email1', 'Email 1'),
            ('email2', 'email2', 'Email 2'),
            ('addressLine1', 'address_line1', 'Address Line 1'),
            ('addressLine2', 'address_line2', 'Address Line 2'),
            ('addressLine3', 'address_line3', 'Address Line 3'),
            ('city', 'city', 'City'),
            ('pincode', 'pincode', 'Pincode'),
            ('state', 'state', 'State'),
            ('country', 'country', 'Country'),
            ('qualification', 'qualification', 'Qualification'),
            ('occupation', 'occupation', 'Occupation'),
            ('designation', 'designation', 'Designation'),
            ('organization', 'organization', 'Organization'),
            ('profession', 'profession', 'Profession'),
            ('professionCode', 'profession_code', 'Profession Code'),
            ('commGridCode', 'communication_grid_code', 'Comm. Grid Code'),
            ('mahila', 'mahila_association_member', 'Mahila Association'),
            ('youth', 'youth_member', 'Youth'),
            ('assocYouth', 'associate_youth_member', 'Associate Youth'),
            ('jrPreInit', 'junior_pre_initiate_member', 'Jr. Pre-Initiate (12-15)'),
            ('srPreInit', 'senior_pre_initiate_member', 'Sr. Pre-Initiate (15-18)'),
            ('crc', 'crc_member', 'CRC'),
            ('cca', 'cca_member', 'Associate Satsangis'),
            ('santSu', 'sant_su_member', 'Sant-Su'),
            ('neeFirst', 'nee_first_name', 'Nee First Name'),
            ('neeMiddle', 'nee_middle_name', 'Nee Middle Name'),
            ('neeLast', 'nee_last_name', 'Nee Last Name'),
            ('fatherTitle', 'father_title', 'Father Title'),
            ('fatherFirstName', 'father_first_name', 'Father First Name'),
            ('fatherMiddleName', 'father_middle_name', 'Father Middle Name'),
            ('fatherLastName', 'father_last_name', 'Father Last Name'),
            ('fatherBranch', 'father_branch', 'Father Branch'),
            ('fatherBslno', 'father_bslno', 'Father BSL'),
            ('fatherUid', 'father_uid', 'Father UID'),
            ('fatherDoi', 'father_doi', 'Father DOI'),
            ('fatherPhone', 'father_phone', 'Father Phone'),
            ('fatherCity', 'father_city', 'Father City'),
            ('fatherState', 'father_state', 'Father State'),
            ('motherTitle', 'mother_title', 'Mother Title'),
            ('motherFirstName', 'mother_first_name', 'Mother First Name'),
            ('motherMiddleName', 'mother_middle_name', 'Mother Middle Name'),
            ('motherLastName', 'mother_last_name', 'Mother Last Name'),
            ('motherBranch', 'mother_branch', 'Mother Branch'),
            ('motherBslno', 'mother_bslno', 'Mother BSL'),
            ('motherUid', 'mother_uid', 'Mother UID'),
            ('motherDoi', 'mother_doi', 'Mother DOI'),
            ('motherPhone', 'mother_phone', 'Mother Phone'),
            ('motherCity', 'mother_city', 'Mother City'),
            ('motherState', 'mother_state', 'Mother State'),
            ('spouseTitle', 'spouse_title', 'Spouse Title'),
            ('spouseFirstName', 'spouse_first_name', 'Spouse First Name'),
            ('spouseMiddleName', 'spouse_middle_name', 'Spouse Middle Name'),
            ('spouseLastName', 'spouse_last_name', 'Spouse Last Name'),
            ('spouseBranch', 'spouse_branch', 'Spouse Branch'),
            ('spouseBslno', 'spouse_bslno', 'Spouse BSL'),
            ('spouseUid', 'spouse_uid', 'Spouse UID'),
            ('spouseDoi', 'spouse_doi', 'Spouse DOI'),
            ('spousePhone', 'spouse_phone', 'Spouse Phone'),
            ('spouseCity', 'spouse_city', 'Spouse City'),
            ('spouseState', 'spouse_state', 'Spouse State'),
            ('ref1Name', 'ref1_name', 'Ref-1 Name'),
            ('ref1Address', 'ref1_address', 'Ref-1 Address'),
            ('ref1Email', 'ref1_email', 'Ref-1 Email'),
            ('ref1Phone', 'ref1_phone', 'Ref-1 Phone'),
            ('ref1Branch', 'ref1_branch', 'Ref-1 Branch'),
            ('ref1Relation', 'ref1_relation', 'Ref-1 Relation'),
            ('ref2Name', 'ref2_name', 'Ref-2 Name'),
            ('ref2Address', 'ref2_address', 'Ref-2 Address'),
            ('ref2Email', 'ref2_email', 'Ref-2 Email'),
            ('ref2Phone', 'ref2_phone', 'Ref-2 Phone'),
            ('ref2Branch', 'ref2_branch', 'Ref-2 Branch'),
            ('ref2Relation', 'ref2_relation', 'Ref-2 Relation'),
            ('dorYouth', 'dor_youth', 'DOR Youth'),
            ('dateOfInitiationNew', 'date_of_initiation_new', 'DOI (New Initiate)'),
            ('dateTransferIn', 'date_transfer_in', 'Date Transfer In'),
            ('transferFromBranch', 'transfer_from_branch', 'Transfer From Branch'),
            ('dateTransferOut', 'date_transfer_out', 'Date Transfer Out'),
            ('transferToBranch', 'transfer_to_branch', 'Transfer To Branch'),
            ('dateOfExpire', 'date_of_expire', 'Date of Expire'),
            ('sevaInterests', 'seva_interests', 'Seva Interests'),
        ]
        current = query("SELECT * FROM member_details WHERE uid=%s", (uid,), one=True) or {}

        d = {k: v for k, v in d.items() if k not in SELF_EDIT_LOCKED_KEYS}
        try:
            _reassign_bsl(uid, current, d)
        except ValueError as e:
            return jsonify({'ok': False, 'error': str(e)}), 409
        _apply_member_update(uid, d)
        after = query("SELECT * FROM member_details WHERE uid=%s", (uid,), one=True) or {}
        audit('SELF_EDIT_MEMBER', f"uid={uid}")

        # Compare against pre-update snapshot
        def _norm(v):
            s = str(v).strip() if v is not None else ''
            return s.split('T')[0] if 'T' in s else s
        changed = [
            label for pk, col, label in field_defs
            if _norm(current.get(col)) != _norm(after.get(col))
        ]
        execute(
            "INSERT INTO member_edit_log (member_uid, member_name, edited_by, fields_changed) VALUES (%s,%s,%s,%s)",
            (uid, after.get('name'), caller_username, ', '.join(changed) if changed else 'no changes')
        )
        return jsonify({'ok': True})

    # Admin full update below
    d = request.json

    # Status-only update (activate/deactivate). Deactivating needs a remark (transfer out, expired, ...).
    if d and set(d.keys()) <= {'status', 'statusRemark'}:
        status = (d.get('status') or 'Activated').strip()
        remark = (d.get('statusRemark') or '').strip()[:500]
        if status != 'Activated' and not remark:
            return jsonify({'ok': False, 'error': 'Please enter a remark for deactivating this member.'}), 400
        row = query("SELECT name FROM member_details WHERE uid=%s", (uid,), one=True) or {}
        execute("UPDATE member_details SET record_status=%s, deactivation_remark=%s WHERE uid=%s",
                (status, remark if status != 'Activated' else None, uid))
        audit('UPDATE_MEMBER_STATUS', f"uid={uid} status={status} remark={remark}")
        _log_admin_edit(uid, row.get('name'), f"Record Status → {status}" + (f" (Remark: {remark})" if remark else ''))
        return jsonify({'ok': True})

    # Full field update (partial: only fields the form sent are written)
    before = query("SELECT * FROM member_details WHERE uid=%s", (uid,), one=True) or {}

    # Category/gender change → next BSL in the new series (checked first so a full series fails cleanly).
    try:
        _reassign_bsl(uid, before, d)
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 409

    # Optional UID change (admin/superadmin only — self-edit never reaches this branch).
    # uid is the primary key so it's handled separately from MEMBER_COLUMN_MAP.
    new_uid = (d.pop('uid', None) or '').strip()
    if new_uid and new_uid != uid:
        if query("SELECT 1 FROM member_details WHERE uid=%s", (new_uid,)):
            return jsonify({'ok': False, 'error': f"UID '{new_uid}' is already in use."}), 409
        execute("UPDATE member_details SET uid=%s WHERE uid=%s", (new_uid, uid))
        execute("UPDATE users SET member_id=%s WHERE member_id=%s", (new_uid, uid))
        audit('CHANGE_MEMBER_UID', f"old={uid} new={new_uid}")
        uid = new_uid

    _apply_member_update(uid, d)
    audit('EDIT_MEMBER', f"uid={uid} name={d.get('name','')}")

    # Record which admin changed which member's fields (superadmin "Admin Edits" log).
    after = query("SELECT * FROM member_details WHERE uid=%s", (uid,), one=True) or {}
    def _norm(v):
        s = str(v).strip() if v is not None else ''
        return s.split('T')[0] if 'T' in s else s
    changed = [c for c in after if c != 'uid' and _norm(before.get(c)) != _norm(after.get(c))]
    if changed:
        _log_admin_edit(uid, d.get('name') or after.get('name'), ', '.join(changed))
    return jsonify({'ok': True})


def _log_admin_edit(member_uid, member_name, fields_changed):
    """Record which admin changed which member (superadmin "Admin Edits" log)."""
    cu = _caller_username()
    urow = query("SELECT name FROM users WHERE LOWER(username)=%s", (cu.lower(),), one=True)
    da = _designated_admin(cu, urow['name'] if urow else None)
    admin_name = (da['name'] if da else (urow['name'] if urow else cu)) or cu
    execute(
        "INSERT INTO admin_edit_log (member_uid, member_name, admin_username, admin_name, fields_changed) "
        "VALUES (%s,%s,%s,%s,%s)",
        (member_uid, member_name, cu, admin_name, fields_changed)
    )


# ═══════════════════════════════════════════
# MEMBER PHOTOS — re-encoded JPEGs outside the web root, served only to the member and admins
# ═══════════════════════════════════════════
PHOTO_DIR = os.environ.get('PHOTO_DIR') or os.path.join(ROOT, 'uploads', 'photos')
os.makedirs(PHOTO_DIR, exist_ok=True)
_PHOTO_MAX_BYTES = 5 * 1024 * 1024
_PHOTO_MAX_SIDE  = 800
_PHOTO_DATA_URL  = re.compile(r'^data:image/(?:jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\s]+)$')
_PHOTO_NAME      = re.compile(r'^[0-9a-f]{32}\.jpg$')


def _save_photo(data_url):
    """Store an uploaded data-URL image and return its file name. It is re-encoded as a plain JPEG,
    which drops EXIF/GPS data and rejects anything that isn't really an image."""
    from PIL import Image, ImageOps
    m = _PHOTO_DATA_URL.match(data_url or '')
    if not m:
        raise ValueError('Please choose a JPG or PNG photo.')
    try:
        raw = base64.b64decode(m.group(1))
    except Exception:
        raise ValueError('The photo could not be read. Please try another one.')
    if len(raw) > _PHOTO_MAX_BYTES:
        raise ValueError('The photo is too large (max 5 MB).')
    Image.MAX_IMAGE_PIXELS = 40_000_000
    name = secrets.token_hex(16) + '.jpg'
    try:
        with Image.open(io.BytesIO(raw)) as img:
            out = ImageOps.exif_transpose(img).convert('RGB')
            out.thumbnail((_PHOTO_MAX_SIDE, _PHOTO_MAX_SIDE))
            out.save(os.path.join(PHOTO_DIR, name), 'JPEG', quality=85, optimize=True)
    except Exception:
        raise ValueError('The photo could not be read. Please try another one.')
    return name


def _remove_photo(name):
    if name and _PHOTO_NAME.match(name):
        try:
            os.remove(os.path.join(PHOTO_DIR, name))
        except OSError:
            pass


def _send_photo(name):
    if not name or not _PHOTO_NAME.match(name) or not os.path.isfile(os.path.join(PHOTO_DIR, name)):
        return jsonify({'ok': False, 'error': 'No photo.'}), 404
    resp = send_from_directory(PHOTO_DIR, name, mimetype='image/jpeg')
    resp.headers['Cache-Control'] = 'private, max-age=86400'
    return resp


def _can_access_photo(uid):
    return _is_admin_session() or (_session_member_uid() or '').strip() == uid


def _log_photo_change(uid, member_name, what):
    if _is_admin_session() and (_session_member_uid() or '').strip() != uid:
        _log_admin_edit(uid, member_name, what)
    else:
        execute(
            "INSERT INTO member_edit_log (member_uid, member_name, edited_by, fields_changed) VALUES (%s,%s,%s,%s)",
            (uid, member_name, _caller_username(), what)
        )
    audit('MEMBER_PHOTO', f"uid={uid} {what}")


@app.route('/api/members/<uid>/photo', methods=['GET'])
def get_member_photo(uid):
    if not _can_access_photo(uid):
        return jsonify({'ok': False, 'error': 'You do not have permission to do that.'}), 403
    row = query("SELECT photo_file FROM member_details WHERE uid=%s", (uid,), one=True) or {}
    return _send_photo(row.get('photo_file'))


@app.route('/api/members/<uid>/photo', methods=['PUT'])
def set_member_photo(uid):
    if not _can_access_photo(uid):
        return jsonify({'ok': False, 'error': 'You do not have permission to do that.'}), 403
    member = query("SELECT name, photo_file FROM member_details WHERE uid=%s", (uid,), one=True)
    if not member:
        return jsonify({'ok': False, 'error': 'Member not found.'}), 404
    try:
        name = _save_photo((request.json or {}).get('image'))
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400
    row = execute(
        "UPDATE member_details SET photo_file=%s, photo_updated_at=NOW() WHERE uid=%s RETURNING photo_updated_at",
        (name, uid), returning=True
    )
    _remove_photo(member['photo_file'])
    _log_photo_change(uid, member['name'], 'Photo updated')
    return jsonify({'ok': True, 'photo_updated_at': str(row['photo_updated_at'])})


@app.route('/api/members/<uid>/photo', methods=['DELETE'])
def delete_member_photo(uid):
    # Photo is mandatory for members: they can replace it, only an admin can remove it.
    if not _is_admin_session():
        return jsonify({'ok': False, 'error': 'Photo is required. Use Change Photo to replace it.'}), 403
    member = query("SELECT name, photo_file FROM member_details WHERE uid=%s", (uid,), one=True)
    if not member:
        return jsonify({'ok': False, 'error': 'Member not found.'}), 404
    if member['photo_file']:
        execute("UPDATE member_details SET photo_file=NULL, photo_updated_at=NOW() WHERE uid=%s", (uid,))
        _remove_photo(member['photo_file'])
        _log_photo_change(uid, member['name'], 'Photo removed')
    return jsonify({'ok': True})


@app.route('/api/pending-members/<int:id>/photo')
def get_pending_photo(id):
    row = query("SELECT photo_file FROM pending_members WHERE id=%s", (id,), one=True) or {}
    return _send_photo(row.get('photo_file'))

@app.route('/api/members/<uid>', methods=['DELETE'])
def delete_member(uid):
    execute("DELETE FROM members WHERE uid=%s", (uid,))
    audit('DELETE_MEMBER', f"uid={uid}")
    return jsonify({'ok': True})

# ═══════════════════════════════════════════
# REG LINKS API
# ═══════════════════════════════════════════
@app.route('/api/reg-links')
def get_reg_links():
    if not _is_admin_session():
        return jsonify([])
    return jsonify(query("SELECT * FROM reg_links ORDER BY id"))

@app.route('/api/reg-links', methods=['POST'])
def add_reg_link():
    d = request.json
    row = execute(
        "INSERT INTO reg_links (title,code,url,active,max_uses,used_count,expiry,created_on) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (d['title'], d['code'], d.get('url',''), d.get('active',True), d.get('maxUses',0), d.get('usedCount',0), d.get('expiry'), d.get('createdOn')),
        returning=True
    )
    audit('ADD_REG_LINK', f"title={d['title']} code={d['code']}")
    return jsonify(row), 201

# AFTER — convert empty string to None so Postgres gets NULL instead of ''
@app.route('/api/reg-links/<int:id>', methods=['PUT'])
def update_reg_link(id):
    d = request.json
    expiry = d.get('expiry') or None          # '' → None → SQL NULL
    execute(
        "UPDATE reg_links SET title=%s,code=%s,url=%s,active=%s,max_uses=%s,used_count=%s,expiry=%s WHERE id=%s",
        (d['title'], d['code'], d.get('url',''), d.get('active',True), d.get('maxUses',0), d.get('usedCount',0), expiry, id)
    )
    audit('EDIT_REG_LINK', f"id={id} title={d['title']}")
    return jsonify({'ok': True})

@app.route('/api/reg-links/<int:id>', methods=['DELETE'])
def delete_reg_link(id):
    execute("DELETE FROM reg_links WHERE id=%s", (id,))
    audit('DELETE_REG_LINK', f"id={id}")
    return jsonify({'ok': True})

# ═══════════════════════════════════════════
# PUBLIC REGISTRATION API
# ═══════════════════════════════════════════
@app.route('/register')
@app.route('/register/<code>')
def register_page(code=None):
    return send_from_directory(os.path.join(ROOT, 'html'), 'register.html')

@app.route('/api/register/<code>')
def validate_reg_link(code):
    link = query("SELECT * FROM reg_links WHERE code=%s AND active=true", (code,), one=True)
    if not link:
        return jsonify({'ok': False, 'error': 'This registration link is invalid or inactive.'}), 404
    if link['expiry'] and link['expiry'] < _dt.date.today():
        return jsonify({'ok': False, 'error': 'This registration link has expired.'}), 410
    if link['max_uses'] and link['used_count'] >= link['max_uses']:
        return jsonify({'ok': False, 'error': 'This registration link has reached its maximum uses.'}), 410
    return jsonify({'ok': True, 'title': link['title'], 'code': link['code']})

@app.route('/api/register/<code>', methods=['POST'])
def submit_registration(code):
    link = query("SELECT * FROM reg_links WHERE code=%s AND active=true", (code,), one=True)
    if not link:
        return jsonify({'ok': False, 'error': 'Invalid or inactive link.'}), 404
    if link['expiry'] and link['expiry'] < _dt.date.today():
        return jsonify({'ok': False, 'error': 'Link has expired.'}), 410
    if link['max_uses'] and link['used_count'] >= link['max_uses']:
        return jsonify({'ok': False, 'error': 'Link has reached maximum uses.'}), 410

    d = request.json or {}
    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({'ok': False, 'error': 'Name is required.'}), 400

    if not d.get('photo'):
        return jsonify({'ok': False, 'error': 'Photo is required.'}), 400
    try:
        photo_file = _save_photo(d['photo'])
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 400

    n = lambda k: d.get(k) or None
    new_row = execute("""
        INSERT INTO pending_members (
            reg_link_code, name, member_type, gender, marital_status, previous_branch,
            uid, date_of_initiation, date_of_registration_jigyasu,
            date_of_first_initiation, date_of_second_initiation,
            date_of_birth, blood_group, caste, nationality, profession, ashram, sn_ext,
            mobile1, mobile2, landline, office_phone, email1, email2,
            address_line1, address_line2, address_line3, city, pincode, state, country,
            qualification, occupation, designation, organization, profession_code,
            father_title, father_first_name, father_middle_name, father_last_name,
            father_branch, father_bslno, father_uid, father_doi, father_phone, father_city, father_state, father_country,
            mother_title, mother_first_name, mother_middle_name, mother_last_name,
            mother_branch, mother_bslno, mother_uid, mother_doi, mother_phone, mother_city, mother_state, mother_country,
            spouse_title, spouse_first_name, spouse_middle_name, spouse_last_name,
            spouse_branch, spouse_bslno, spouse_uid, spouse_doi, spouse_phone, spouse_city, spouse_state, spouse_country,
            nee_first_name, nee_middle_name, nee_last_name,
            mahila_association_member, youth_member, associate_youth_member,
            junior_pre_initiate_member, senior_pre_initiate_member,
            crc_member, cca_member, sant_su_member,
            ref1_name, ref1_address, ref1_email, ref1_phone, ref1_branch, ref1_relation,
            ref2_name, ref2_address, ref2_email, ref2_phone, ref2_branch, ref2_relation,
            notes, seva_interests
        ) VALUES (
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,
            %s,%s,%s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,
            %s,%s,%s,%s,%s,%s,
            %s,%s
        ) RETURNING id
    """, (
        code, name, n('memberType'), n('gender'), n('maritalStatus'), n('previousBranch'),
        n('uid'), n('dateOfInitiation'), n('dateOfRegistrationJigyasu'),
        n('dateOfFirstInitiation'), n('dateOfSecondInitiation'),
        n('dateOfBirth'), n('bloodGroup'), n('caste'), n('nationality'), n('profession'), n('ashram'), n('snExt'),
        n('mobile1'), n('mobile2'), n('landline'), n('officePhone'), n('email1'), n('email2'),
        n('addressLine1'), n('addressLine2'), n('addressLine3'), n('city'), n('pincode'), n('state'), n('country'),
        n('qualification'), n('occupation'), n('designation'), n('organization'), n('professionCode'),
        n('fatherTitle'), n('fatherFirstName'), n('fatherMiddleName'), n('fatherLastName'),
        n('fatherBranch'), n('fatherBslno'), n('fatherUid'), n('fatherDoi'), n('fatherPhone'), n('fatherCity'), n('fatherState'), n('fatherCountry'),
        n('motherTitle'), n('motherFirstName'), n('motherMiddleName'), n('motherLastName'),
        n('motherBranch'), n('motherBslno'), n('motherUid'), n('motherDoi'), n('motherPhone'), n('motherCity'), n('motherState'), n('motherCountry'),
        n('spouseTitle'), n('spouseFirstName'), n('spouseMiddleName'), n('spouseLastName'),
        n('spouseBranch'), n('spouseBslno'), n('spouseUid'), n('spouseDoi'), n('spousePhone'), n('spouseCity'), n('spouseState'), n('spouseCountry'),
        n('neeFirstName'), n('neeMiddleName'), n('neeLastName'),
        n('mahilaAssociationMember'), n('youthMember'), n('associateYouthMember'),
        n('juniorPreInitiateMember'), n('seniorPreInitiateMember'),
        n('crcMember'), n('ccaMember'), n('santSuMember'),
        n('ref1Name'), n('ref1Address'), n('ref1Email'), n('ref1Phone'), n('ref1Branch'), n('ref1Relation'),
        n('ref2Name'), n('ref2Address'), n('ref2Email'), n('ref2Phone'), n('ref2Branch'), n('ref2Relation'),
        n('notes'), n('sevaInterests')
    ), returning=True)
    if photo_file:
        execute("UPDATE pending_members SET photo_file=%s WHERE id=%s", (photo_file, new_row['id']))
    execute("UPDATE reg_links SET used_count=used_count+1 WHERE code=%s", (code,))
    audit('REGISTRATION_SUBMIT', f"code={code} name={name}")
    return jsonify({'ok': True, 'message': 'Registration submitted successfully! An administrator will review your details.'}), 201

@app.route('/api/pending-members')
def get_pending_members():
    return jsonify(query("SELECT * FROM pending_members ORDER BY submitted_at DESC"))

@app.route('/api/pending-members/<int:id>/approve', methods=['POST'])
def approve_pending_member(id):
    row = query("SELECT * FROM pending_members WHERE id=%s", (id,), one=True)
    if not row:
        return jsonify({'ok': False, 'error': 'Not found'}), 404

    actor = _actor('unknown')
    
    uid = (row.get('uid') or '').strip() or f"PENDING-{id}"

    # Auto-assign BSL and category
    category = determine_member_category(row)
    try:
        bsl = get_next_bsl(category, row.get('gender'))
    except ValueError as e:
        return jsonify({'ok': False, 'error': str(e)}), 409
    
    # Check UID uniqueness based on member type
    if category == 'Superhumane':
        if not uid.startswith('PENDING-') and query("SELECT 1 FROM superhumane_details WHERE uid=%s", (uid,)):
            return jsonify({'ok': False, 'error': f"UID '{uid}' is already in use in Superhumane records"}), 409
        
        # Build address from parts
        addr_parts = [row.get('address_line1'), row.get('address_line2'), row.get('address_line3'),
                      row.get('city'), row.get('state'), row.get('pincode'), row.get('country')]
        full_address = ', '.join(p for p in addr_parts if p) or None
        
        # Build father name from parts
        father_name = ' '.join(filter(None, [row.get('father_title'), row.get('father_first_name'), 
                                              row.get('father_middle_name'), row.get('father_last_name')])) or None
        mother_name = ' '.join(filter(None, [row.get('mother_title'), row.get('mother_first_name'), 
                                              row.get('mother_middle_name'), row.get('mother_last_name')])) or None
        
        execute("""
            INSERT INTO superhumane_details (
                uid, bsl, name, date_of_birth, gender,
                father_name, father_contact, father_uid, father_doi,
                mother_name, mother_contact, mother_uid, mother_doi,
                address, member_type, branch
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s
            )
        """, (
            uid, bsl, row['name'], row['date_of_birth'], row.get('gender'),
            father_name, row.get('father_phone'), row.get('father_uid'), row.get('father_doi'),
            mother_name, row.get('mother_phone'), row.get('mother_uid'), row.get('mother_doi'),
            full_address, 'Superhumane', 'Soaminagar Branch Delhi'
        ))
    else:
        # Initiated or Jigyasu → member_details
        if not uid.startswith('PENDING-') and query("SELECT 1 FROM member_details WHERE uid=%s", (uid,)):
            return jsonify({'ok': False, 'error': f"UID '{uid}' is already in use"}), 409
        
        # Mandatory Form A text columns must never be NULL (enforced NOT NULL in schema)
        for _c in MANDATORY_NA_COLUMNS:
            if not row.get(_c):
                row[_c] = 'N/A'
        category = category or 'N/A'
        execute("""
            INSERT INTO member_details (
                uid, name, date_of_initiation, date_of_registration_jigyasu,
                date_of_first_initiation, date_of_second_initiation,
                date_of_birth, blood_group, caste, nationality, profession, ashram, sn_ext,
                mobile1, mobile2, landline, office_phone, email1, email2,
                address_line1, address_line2, address_line3, city, pincode, state, country,
                qualification, occupation, designation, organization, profession_code,
                father_title, father_first_name, father_middle_name, father_last_name,
                father_branch, father_bslno, father_uid, father_doi, father_phone, father_city, father_state, father_country,
                mother_title, mother_first_name, mother_middle_name, mother_last_name,
                mother_branch, mother_bslno, mother_uid, mother_doi, mother_phone, mother_city, mother_state, mother_country,
                spouse_title, spouse_first_name, spouse_middle_name, spouse_last_name,
                spouse_branch, spouse_bslno, spouse_uid, spouse_doi, spouse_phone, spouse_city, spouse_state, spouse_country,
                nee_first_name, nee_middle_name, nee_last_name,
                mahila_association_member, youth_member, associate_youth_member,
                junior_pre_initiate_member, senior_pre_initiate_member,
                crc_member, cca_member, sant_su_member,
                ref1_name, ref1_address, ref1_email, ref1_phone, ref1_branch, ref1_relation,
                ref2_name, ref2_address, ref2_email, ref2_phone, ref2_branch, ref2_relation,
                seva_interests,
                record_status, bsl, category, gender, marital_status, previous_branch
            ) VALUES (
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,
                %s,
                'Activated', %s, %s, %s, %s, %s
            )
        """, (
            uid, row['name'], row.get('date_of_initiation'), row.get('date_of_registration_jigyasu'),
            row.get('date_of_first_initiation'), row.get('date_of_second_initiation'),
            row['date_of_birth'], row['blood_group'], row['caste'], row['nationality'], row['profession'], row['ashram'], row.get('sn_ext'),
            row['mobile1'], row['mobile2'], row['landline'], row['office_phone'], row['email1'], row['email2'],
            row['address_line1'], row['address_line2'], row['address_line3'], row['city'], row['pincode'], row['state'], row['country'],
            row['qualification'], row['occupation'], row['designation'], row['organization'], row.get('profession_code'),
            row['father_title'], row['father_first_name'], row['father_middle_name'], row['father_last_name'],
            row['father_branch'], row['father_bslno'], row['father_uid'], row['father_doi'], row['father_phone'], row['father_city'], row['father_state'], row.get('father_country'),
            row['mother_title'], row['mother_first_name'], row['mother_middle_name'], row['mother_last_name'],
            row['mother_branch'], row['mother_bslno'], row['mother_uid'], row['mother_doi'], row['mother_phone'], row['mother_city'], row['mother_state'], row.get('mother_country'),
            row['spouse_title'], row['spouse_first_name'], row['spouse_middle_name'], row['spouse_last_name'],
            row['spouse_branch'], row['spouse_bslno'], row['spouse_uid'], row['spouse_doi'], row['spouse_phone'], row['spouse_city'], row['spouse_state'], row.get('spouse_country'),
            row['nee_first_name'], row['nee_middle_name'], row['nee_last_name'],
            row['mahila_association_member'], row['youth_member'], row['associate_youth_member'],
            row['junior_pre_initiate_member'], row['senior_pre_initiate_member'],
            row['crc_member'], row['cca_member'], row['sant_su_member'],
            row['ref1_name'], row['ref1_address'], row['ref1_email'], row['ref1_phone'], row['ref1_branch'], row['ref1_relation'],
            row['ref2_name'], row['ref2_address'], row['ref2_email'], row['ref2_phone'], row['ref2_branch'], row['ref2_relation'],
            row.get('seva_interests'),
            bsl, category, row.get('gender') or 'N/A', row.get('marital_status'), row.get('previous_branch')
        ))
        if row.get('photo_file'):
            execute("UPDATE member_details SET photo_file=%s, photo_updated_at=NOW() WHERE uid=%s",
                    (row['photo_file'], uid))
    
    execute(
        "UPDATE pending_members SET status='approved', reviewed_at=NOW(), reviewed_by=%s WHERE id=%s",
        (actor, id)
    )
    audit('APPROVE_REGISTRATION', f"id={id} name={row['name']} uid={uid or 'pending'} bsl={bsl} category={category}")

    # Send approval email if applicant provided an email
    to_email = row.get('email1') or row.get('email2')
    if to_email:
        def _r(field): return row.get(field) or '—'
        def _date(field):
            v = row.get(field)
            return str(v)[:10] if v else '—'
        def _row(label, value):
            if not value or value == '—': return ''
            return f'<tr><td style="padding:6px 12px;color:#666;font-size:0.82rem;white-space:nowrap;vertical-align:top">{label}</td><td style="padding:6px 12px;color:#222;font-size:0.82rem">{value}</td></tr>'

        addr_parts = [row.get('address_line1'), row.get('address_line2'), row.get('address_line3'),
                      row.get('city'), row.get('state'), row.get('pincode'), row.get('country')]
        address = ', '.join(p for p in addr_parts if p)

        father_name = ' '.join(filter(None, [row.get('father_title'), row.get('father_first_name'), row.get('father_middle_name'), row.get('father_last_name')]))
        mother_name = ' '.join(filter(None, [row.get('mother_title'), row.get('mother_first_name'), row.get('mother_middle_name'), row.get('mother_last_name')]))
        spouse_name = ' '.join(filter(None, [row.get('spouse_title'), row.get('spouse_first_name'), row.get('spouse_middle_name'), row.get('spouse_last_name')]))

        send_email(
            to_addr  = to_email,
            subject  = 'Your Registration is Approved — Soaminagar Branch Delhi',
            html_body= f"""
<!DOCTYPE html>
<html>
<body style="margin:0;padding:0;background:#f4f4f4;font-family:'Segoe UI',Arial,sans-serif">
<table width="100%" cellpadding="0" cellspacing="0">
<tr><td align="center" style="padding:40px 20px">
  <table width="600" style="background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 4px 20px rgba(0,0,0,0.1)">
    <!-- Header -->
    <tr><td style="background:#1a2d5a;padding:32px;text-align:center">
      <div style="font-size:2rem"></div>
      <h1 style="color:#f4a124;font-size:1.4rem;margin:10px 0 4px;font-family:Georgia,serif">Soaminagar Branch Delhi</h1>
      <p style="color:rgba(255,255,255,0.7);margin:0;font-size:0.85rem">Ra Dha Sva Aa Mi</p>
    </td></tr>
    <!-- Body -->
    <tr><td style="padding:32px 36px">
      <h2 style="color:#1a2d5a;margin:0 0 8px;font-size:1.2rem">Registration Approved</h2>
      <p style="color:#444;line-height:1.6;margin:0 0 24px">
        Dear <strong>{_r('name')}</strong>, your membership registration has been
        <strong style="color:#16a34a">approved</strong>. Your details are below for your records.
      </p>

      <!-- Personal Details -->
      <p style="margin:0 0 8px;font-weight:600;color:#1a2d5a;font-size:0.85rem;text-transform:uppercase;letter-spacing:.04em">Personal Details</p>
      <table style="width:100%;border-collapse:collapse;margin-bottom:20px;background:#fafafa;border-radius:8px">
        {_row('Member UID', '' if uid.startswith('PENDING-') else uid)}
        {_row('Branch Serial No.', bsl)}
        {_row('Member Type', category)}
        {_row('Full Name', _r('name'))}
        {_row('Date of Birth', _date('date_of_birth'))}
        {_row('Blood Group', _r('blood_group'))}
        {_row('Caste', _r('caste'))}
        {_row('Nationality', _r('nationality'))}
        {_row('Profession', _r('profession'))}
        {_row('Ashram', _r('ashram'))}
        {_row('Date of Reg. (Jigyasu)', _date('date_of_registration_jigyasu'))}
        {_row('Date of 1st Initiation', _date('date_of_first_initiation'))}
        {_row('Date of 2nd Initiation', _date('date_of_second_initiation'))}
      </table>

      <!-- Contact -->
      <p style="margin:0 0 8px;font-weight:600;color:#1a2d5a;font-size:0.85rem;text-transform:uppercase;letter-spacing:.04em">Contact</p>
      <table style="width:100%;border-collapse:collapse;margin-bottom:20px;background:#fafafa;border-radius:8px">
        {_row('Mobile 1', _r('mobile1'))}
        {_row('Mobile 2', _r('mobile2'))}
        {_row('Landline', _r('landline'))}
        {_row('Email 1', _r('email1'))}
        {_row('Email 2', _r('email2'))}
        {_row('Address', address or '—')}
      </table>

      <!-- Professional -->
      <p style="margin:0 0 8px;font-weight:600;color:#1a2d5a;font-size:0.85rem;text-transform:uppercase;letter-spacing:.04em">Professional</p>
      <table style="width:100%;border-collapse:collapse;margin-bottom:20px;background:#fafafa;border-radius:8px">
        {_row('Qualification', _r('qualification'))}
        {_row('Occupation', _r('occupation'))}
        {_row('Designation', _r('designation'))}
        {_row('Organization', _r('organization'))}
      </table>

      <!-- Family -->
      {'<p style="margin:0 0 8px;font-weight:600;color:#1a2d5a;font-size:0.85rem;text-transform:uppercase;letter-spacing:.04em">Family</p><table style="width:100%;border-collapse:collapse;margin-bottom:20px;background:#fafafa;border-radius:8px">' + _row("Father", father_name or '—') + _row("Father UID", _r('father_uid')) + _row("Mother", mother_name or '—') + _row("Mother UID", _r('mother_uid')) + _row("Spouse", spouse_name or '—') + _row("Spouse UID", _r('spouse_uid')) + '</table>' if any([father_name, mother_name, spouse_name]) else ''}

      <p style="color:#888;font-size:0.82rem;margin:0">
        Please keep your Member UID safe. If any details are incorrect, contact your branch secretary.
      </p>

      <!-- Seva Interests -->
      {'<p style="margin:24px 0 8px;font-weight:600;color:#1a2d5a;font-size:0.85rem;text-transform:uppercase;letter-spacing:.04em">Seva Interests</p><div style="background:#fff8f0;border-left:4px solid #e07b29;padding:12px 16px;border-radius:6px;color:#555;font-size:0.85rem">' + _r('seva_interests') + '</div>' if row.get('seva_interests') else ''}
    </td></tr>
    <!-- Footer -->
    <tr><td style="background:#f8f8f8;padding:16px 36px;border-top:1px solid #eee;text-align:center">
      <p style="color:#aaa;font-size:0.76rem;margin:0">Automated message from Soaminagar Branch Delhi portal.</p>
    </td></tr>
  </table>
</td></tr>
</table>
</body>
</html>"""
        )

    # Applicants without a UID get an internal placeholder key; it is never shown to anyone.
    return jsonify({'ok': True, 'uid': '' if uid.startswith('PENDING-') else uid})

@app.route('/api/pending-members/<int:id>/reject', methods=['POST'])
def reject_pending_member(id):
    actor = _actor('unknown')
    execute(
        "UPDATE pending_members SET status='rejected', reviewed_at=NOW(), reviewed_by=%s WHERE id=%s",
        (actor, id)
    )
    audit('REJECT_REGISTRATION', f"id={id}")
    return jsonify({'ok': True})

# ═══════════════════════════════════════════
# ANNOUNCEMENTS API
# ═══════════════════════════════════════════
@app.route('/api/announcements')
def get_announcements():
    return jsonify(query("SELECT * FROM announcements ORDER BY date DESC"))

@app.route('/api/announcements', methods=['POST'])
def add_announcement():
    d = request.json
    row = execute(
        "INSERT INTO announcements (title,content,date,author,priority,active) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (d['title'], d.get('content',''), d.get('date'), d.get('author','Admin'), d.get('priority','medium'), d.get('active',True)),
        returning=True
    )
    audit('ADD_ANNOUNCEMENT', f"title={d['title']}")
    return jsonify(row), 201

@app.route('/api/announcements/<int:id>', methods=['PUT'])
def update_announcement(id):
    d = request.json
    execute(
        "UPDATE announcements SET title=%s,content=%s,date=%s,author=%s,priority=%s,active=%s WHERE id=%s",
        (d['title'], d.get('content',''), d.get('date'), d.get('author','Admin'), d.get('priority','medium'), d.get('active',True), id)
    )
    audit('EDIT_ANNOUNCEMENT', f"id={id} title={d['title']} active={d.get('active',True)}")
    return jsonify({'ok': True})

@app.route('/api/announcements/<int:id>', methods=['DELETE'])
def delete_announcement(id):
    execute("DELETE FROM announcements WHERE id=%s", (id,))
    audit('DELETE_ANNOUNCEMENT', f"id={id}")
    return jsonify({'ok': True})

# ═══════════════════════════════════════════
# ATTENDANCE APIs
# ═══════════════════════════════════════════
@app.route('/api/attendance/esatsang')
def get_esatsang():
    uid        = request.args.get('uid', '').strip()
    page       = request.args.get('page')
    per_page   = request.args.get('per_page')
    search     = request.args.get('search', '').strip()
    evt_filter = request.args.get('event', '').strip()
    br_filter  = request.args.get('branch', '').strip()
    tp_filter  = request.args.get('type', '').strip().upper()
    date_from  = request.args.get('date_from', '').strip()
    date_to    = request.args.get('date_to', '').strip()

    if not _is_admin_session():
        uid = (_session_member_uid() or '').strip()
        if not uid:
            return jsonify({'rows': [], 'total': 0, 'page': 1, 'pages': 1})

    if uid:
        # Member view: only their own records
        rows = query(
            "SELECT * FROM esatsang_attendance WHERE member_uid = %s ORDER BY attendance_date DESC NULLS LAST, id DESC",
            (uid,)
        )
        return jsonify({'rows': rows, 'total': len(rows), 'page': 1, 'pages': 1})

    # Build WHERE clause from optional filters
    conds, params = [], []
    if search:
        # Split into words so "mohit taneja" matches "Mohit Kumar Taneja"
        words = [w for w in search.lower().split() if w]
        full_name = "LOWER(COALESCE(first_name,'') || ' ' || COALESCE(middle_name,'') || ' ' || COALESCE(last_name,''))"
        for word in words:
            w = f'%{word}%'
            conds.append(
                f"({full_name} LIKE %s"
                " OR LOWER(COALESCE(member_uid,'')) LIKE %s"
                " OR LOWER(COALESCE(member_id,'')) LIKE %s)"
            )
            params.extend([w, w, w])
    if evt_filter:
        conds.append("event_name = %s");  params.append(evt_filter)
    if br_filter:
        conds.append("branch_name = %s"); params.append(br_filter)
    if tp_filter:
        conds.append("UPPER(COALESCE(attendance_type,'')) = %s"); params.append(tp_filter)
    if date_from:
        conds.append("attendance_date >= %s"); params.append(date_from)
    if date_to:
        conds.append("attendance_date <= %s"); params.append(date_to)

    where      = ('WHERE ' + ' AND '.join(conds)) if conds else ''
    params_tup = tuple(params)

    # Only fetch dropdown metadata (events/branches) when the client needs it
    need_meta = request.args.get('need_meta') == '1'
    if need_meta:
        events   = [r['event_name']  for r in query(
            "SELECT DISTINCT event_name  FROM esatsang_attendance WHERE event_name  IS NOT NULL ORDER BY event_name")]
        branches = [r['branch_name'] for r in query(
            "SELECT DISTINCT branch_name FROM esatsang_attendance WHERE branch_name IS NOT NULL ORDER BY branch_name")]
    else:
        events, branches = None, None

    if page is not None and per_page is not None:
        page     = max(1, int(page))
        per_page = max(1, min(500, int(per_page)))
        offset   = (page - 1) * per_page

        # Aggregate stats for the matching records
        stats = query(
            f"""SELECT COUNT(*) AS total,
                       SUM(CASE WHEN UPPER(COALESCE(attendance_type,''))='AUDIO' THEN 1 ELSE 0 END) AS audio_count,
                       SUM(CASE WHEN UPPER(COALESCE(attendance_type,''))='VIDEO' THEN 1 ELSE 0 END) AS video_count,
                       COUNT(DISTINCT branch_name) AS branch_count,
                       MIN(attendance_date) AS min_date,
                       MAX(attendance_date) AS max_date
                FROM esatsang_attendance {where}""",
            params_tup or None, one=True
        )
        rows = query(
            f"SELECT * FROM esatsang_attendance {where} ORDER BY attendance_date DESC NULLS LAST, id DESC LIMIT %s OFFSET %s",
            params_tup + (per_page, offset)
        )
        total = int(stats['total'] or 0)
        resp  = {
            'rows':         rows,
            'total':        total,
            'page':         page,
            'pages':        -(-total // per_page) if per_page else 1,
            'audio_count':  int(stats['audio_count']  or 0),
            'video_count':  int(stats['video_count']  or 0),
            'branch_count': int(stats['branch_count'] or 0),
            'min_date':     str(stats['min_date'])[:10] if stats['min_date'] else '',
            'max_date':     str(stats['max_date'])[:10] if stats['max_date'] else '',
        }
        if events   is not None: resp['events']   = events
        if branches is not None: resp['branches'] = branches
        return jsonify(resp)

    # No pagination params — return all records (used by export)
    rows = query(
        f"SELECT * FROM esatsang_attendance {where} ORDER BY attendance_date DESC NULLS LAST, id DESC",
        params_tup or None
    )
    return jsonify({'rows': rows, 'total': len(rows), 'page': 1, 'pages': 1})

@app.route('/api/attendance/esatsang/upload', methods=['POST'])
def upload_esatsang_attendance():
    """Accept xlsx or csv, parse, and import into esatsang_attendance.
    Streams rows in batches to avoid OOM on large files (150k+ rows).
    """
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided.'}), 400
    f = request.files['file']
    filename = f.filename.lower()

    BATCH_SIZE = 5000

    def find_col(hdrs, *keywords):
        norm = lambda s: s.upper().replace(' ', '_').replace('-', '_')
        for h in hdrs:
            hn = norm(h)
            if any(kw in hn for kw in keywords):
                return h
        return None

    def sv(row, col):
        return str(row.get(col, '') or '').strip() if col else ''

    def row_to_tuple(r, cols):
        col_date, col_mid, col_event, col_first, col_mid_nm, col_last, col_uid, col_branch, col_loc, col_type = cols
        return (
            sv(r, col_date) or None,
            sv(r, col_mid),
            sv(r, col_event),
            sv(r, col_first),
            sv(r, col_mid_nm),
            sv(r, col_last),
            sv(r, col_uid),
            sv(r, col_branch),
            sv(r, col_loc),
            sv(r, col_type),
        )

    def iter_rows_csv(file_obj):
        """Yield (headers, row_iter) without loading all rows into memory."""
        import csv, io
        wrapper = io.TextIOWrapper(file_obj.stream, encoding='utf-8-sig')
        reader  = csv.DictReader(wrapper)
        hdrs    = reader.fieldnames or []
        # fieldnames are populated after first iteration starts
        for row in reader:
            if not hdrs:
                hdrs = reader.fieldnames or []
            yield hdrs, row

    def iter_rows_excel(file_obj):
        """Yield (headers, row_iter) using read_only streaming mode."""
        import openpyxl, io
        data = file_obj.read()
        wb   = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws   = wb.active
        headers = None
        for row in ws.iter_rows(values_only=True):
            if headers is None:
                headers = [str(h).strip() if h is not None else '' for h in row]
                continue
            yield headers, dict(zip(headers, [str(c).strip() if c is not None else '' for c in row]))
        wb.close()

    try:
        from db import get_conn
        import psycopg2.extras, psycopg2

        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE UNIQUE INDEX IF NOT EXISTS uq_esatsang_date_member_event
                    ON esatsang_attendance (attendance_date, member_id, event_name)
                """)
                cur.execute("SELECT count(*) FROM esatsang_attendance")
                before = cur.fetchone()[0]

            conn.commit()

            # --- stream and insert in batches ---
            cols      = None
            batch     = []
            total_in  = 0
            total_sk  = 0

            if filename.endswith('.csv'):
                row_iter = iter_rows_csv(f)
            elif filename.endswith(('.xlsx', '.xlsm', '.xls')):
                row_iter = iter_rows_excel(f)
            else:
                return jsonify({'ok': False, 'error': 'Unsupported file type. Use .xlsx or .csv'}), 400

            def flush_batch(cur, batch):
                if not batch:
                    return 0
                psycopg2.extras.execute_values(
                    cur,
                    """INSERT INTO esatsang_attendance
                       (attendance_date, member_id, event_name, first_name, middle_name,
                        last_name, member_uid, branch_name, location, attendance_type)
                       VALUES %s
                       ON CONFLICT (attendance_date, member_id, event_name) DO NOTHING""",
                    batch,
                    page_size=BATCH_SIZE
                )
                return cur.rowcount

            with conn.cursor() as cur:
                for item in row_iter:
                    if filename.endswith('.csv'):
                        hdrs, row = item
                    else:
                        hdrs, row = item

                    if cols is None:
                        col_date   = find_col(hdrs, 'ATTENDANCE_DATE', 'DATE', 'ATT_DATE')
                        col_mid    = find_col(hdrs, 'MEMBER_ID', 'MID', 'MEMB_ID', 'MEMBER_I')
                        col_event  = find_col(hdrs, 'EVENT_NAME', 'EVENT')
                        col_first  = find_col(hdrs, 'FIRST_NAME', 'FIRST')
                        col_mid_nm = find_col(hdrs, 'MIDDLE_NAME', 'MIDDLE')
                        col_last   = find_col(hdrs, 'LAST_NAME', 'LAST')
                        col_uid    = find_col(hdrs, 'MEMBER_UID', 'UID')
                        col_branch = find_col(hdrs, 'BRANCH_NAME', 'BRANCH')
                        col_loc    = find_col(hdrs, 'LOCATION', 'LOC')
                        col_type   = find_col(hdrs, 'ATTENDANCE_TYPE', 'ATT_TYPE', 'TYPE')
                        cols = (col_date, col_mid, col_event, col_first, col_mid_nm,
                                col_last, col_uid, col_branch, col_loc, col_type)

                    # skip empty rows
                    if not (sv(row, col_mid) or sv(row, col_first) or sv(row, col_uid)):
                        continue

                    batch.append(row_to_tuple(row, cols))

                    if len(batch) >= BATCH_SIZE:
                        inserted = flush_batch(cur, batch)
                        total_in += inserted
                        total_sk += len(batch) - inserted
                        batch = []

                # flush remaining
                if batch:
                    inserted = flush_batch(cur, batch)
                    total_in += inserted
                    total_sk += len(batch) - inserted

            conn.commit()
            audit('UPLOAD_ESATSANG_ATTENDANCE', f"file={f.filename} inserted={total_in} skipped={total_sk}")
            return jsonify({'ok': True, 'count': total_in, 'skipped': total_sk}), 201

        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/attendance/branch')
def get_branch_attendance():
    return jsonify(query("SELECT * FROM branch_attendance ORDER BY member_name"))

@app.route('/api/attendance/branch/upload', methods=['POST'])
def upload_branch_attendance():
    """Accept an xlsx or csv file upload, parse it, and import into branch_attendance."""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided.'}), 400

    f = request.files['file']
    filename = f.filename.lower()

    rows = []
    try:
        if filename.endswith('.csv'):
            import csv, io
            text = f.read().decode('utf-8-sig')  # strips BOM if present
            reader = csv.DictReader(io.StringIO(text))
            raw = list(reader)
            headers = reader.fieldnames or []
        elif filename.endswith(('.xlsx', '.xlsm', '.xls')):
            import openpyxl, io
            wb = openpyxl.load_workbook(io.BytesIO(f.read()), data_only=True)
            ws = wb.active
            all_rows = list(ws.iter_rows(values_only=True))
            if not all_rows:
                return jsonify({'ok': False, 'error': 'Empty workbook.'}), 400
            headers = [str(h).strip() if h is not None else '' for h in all_rows[0]]
            raw = [dict(zip(headers, [str(c).strip() if c is not None else '' for c in row])) for row in all_rows[1:]]
        else:
            return jsonify({'ok': False, 'error': 'Unsupported file type. Use .xlsx or .csv'}), 400

        # Flexible column detection (case-insensitive, underscore/space-insensitive)
        def find_col(headers, *keywords):
            norm = lambda s: s.upper().replace(' ','_').replace('-','_')
            for h in headers:
                hn = norm(h)
                if any(kw in hn for kw in keywords):
                    return h
            return None

        col_id   = find_col(headers, 'MEMBER_ID', 'MID', 'MEMB_ID')
        col_name = find_col(headers, 'MEMBER_NAME', 'NAME', 'FULL_NAME')
        col_att  = find_col(headers, 'EVENTS_ATT', 'ATTENDED', 'ATT')
        col_tot  = find_col(headers, 'TOTAL', 'TOT_EVENTS', 'MAX_EVENTS')
        col_br   = find_col(headers, 'BRANCH')

        missing = [k for k, v in [('Member ID', col_id), ('Member Name', col_name),
                                   ('Events Attended', col_att), ('Total Events', col_tot),
                                   ('Branch', col_br)] if not v]
        if missing:
            return jsonify({
                'ok': False,
                'error': f"Could not detect columns: {', '.join(missing)}. "
                         f"Columns found: {', '.join(headers)}"
            }), 400

        def safe_int(v):
            try: return int(float(str(v).strip() or 0))
            except: return 0

        parsed = [
            {
                'memberId':     str(r.get(col_id, '') or '').strip(),
                'memberName':   str(r.get(col_name, '') or '').strip(),
                'eventsAttended': safe_int(r.get(col_att, 0)),
                'totalEvents':  safe_int(r.get(col_tot, 0)),
                'branch':       str(r.get(col_br, '') or '').strip(),
            }
            for r in raw if str(r.get(col_name, '') or '').strip()
        ]

        if not parsed:
            return jsonify({'ok': False, 'error': 'No valid data rows found.'}), 400

        execute("DELETE FROM branch_attendance")
        for r in parsed:
            execute(
                "INSERT INTO branch_attendance (member_id, member_name, events_attended, total_branch_events, branch_name) VALUES (%s,%s,%s,%s,%s)",
                (r['memberId'], r['memberName'], r['eventsAttended'], r['totalEvents'], r['branch'])
            )
        audit('UPLOAD_BRANCH_ATTENDANCE', f"file={f.filename} rows={len(parsed)}")
        return jsonify({'ok': True, 'count': len(parsed)}), 201

    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500

@app.route('/api/attendance/haazri')
def get_haazri():
    return jsonify(query("SELECT * FROM haazri_attendance ORDER BY id"))

@app.route('/api/attendance/haazri', methods=['POST'])
def add_haazri_batch():
    """Accept an array of haazri records."""
    rows = request.json or []
    for r in rows:
        execute(
            "INSERT INTO haazri_attendance (uid,name,date_time_str,haazri_id,event_name,branch_name,geolocation_name) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (r.get('uid',''), r.get('name',''), r.get('dateTimeStr',''), r.get('haazriId',''), r.get('eventName',''), r.get('branchName',''), r.get('geolocationName',''))
        )
    return jsonify({'ok': True, 'count': len(rows)}), 201

# ═══════════════════════════════════════════
# DASHBOARD STATS (computed)
# ═══════════════════════════════════════════
@app.route('/api/dashboard/stats')
def dashboard_stats():
    stats = {}
    # Members — from member_details
    memberCount = query("SELECT count(*) as c FROM member_details", one=True)['c']
    superhumaneCount = query("SELECT count(*) as c FROM superhumane_details", one=True)['c']
    stats['memberCount']     = memberCount
    stats['superhumaneCount'] = superhumaneCount
    stats['totalMembers']    = memberCount + superhumaneCount  # Combined total
    stats['activeMembers']   = query("SELECT count(*) as c FROM member_details WHERE record_status='Activated'", one=True)['c']
    stats['transferIn']      = query("SELECT count(*) as c FROM member_details WHERE date_transfer_in IS NOT NULL", one=True)['c']
    stats['transferOut']     = query("SELECT count(*) as c FROM member_details WHERE date_transfer_out IS NOT NULL", one=True)['c']
    stats['expired']         = query("SELECT count(*) as c FROM member_details WHERE date_of_expire IS NOT NULL AND date_of_expire < CURRENT_DATE", one=True)['c']
    stats['pendingApprovals'] = query("SELECT count(*) as c FROM pending_members WHERE status='pending'", one=True)['c']
    # Reg links
    stats['activeRegLinks']  = query("SELECT count(*) as c FROM reg_links WHERE active=true", one=True)['c']
    # Zones
    stats['activeZones']     = query("SELECT count(*) as c FROM zones WHERE active=true", one=True)['c']
    stats['inactiveZones']   = query("SELECT count(*) as c FROM zones WHERE active=false", one=True)['c']
    stats['membersWithZone'] = query("SELECT count(*) as c FROM member_details WHERE city IS NOT NULL AND city != ''", one=True)['c']
    # Branch (no branches table, derive from member_details)
    stats['activeBranchCodes']   = query("SELECT count(DISTINCT branch_id_card_received) as c FROM member_details WHERE branch_id_card_received IS NOT NULL AND branch_id_card_received != ''", one=True)['c']
    stats['inactiveBranchCodes'] = 0
    stats['membersWithBranch']   = query("SELECT count(*) as c FROM member_details WHERE branch_id_card_received IS NOT NULL AND branch_id_card_received != ''", one=True)['c']
    return jsonify(stats)

@app.route('/api/dashboard/attendance-stats')
def dashboard_attendance_stats():
    esatsang_count = query("SELECT count(*) as c FROM esatsang_attendance", one=True)['c']
    audio = query("SELECT count(*) as c FROM esatsang_attendance WHERE attendance_type='AUDIO'", one=True)['c']
    video = query("SELECT count(*) as c FROM esatsang_attendance WHERE attendance_type='VIDEO'", one=True)['c']
    branch_total = query("SELECT count(*) as c FROM branch_attendance", one=True)['c']
    branch_attended = query("SELECT count(*) as c FROM branch_attendance WHERE events_attended > 0", one=True)['c']
    latest_date = query("SELECT MAX(attendance_date) as d FROM esatsang_attendance", one=True)
    return jsonify({
        'esatsangCount': esatsang_count,
        'audioCount': audio,
        'videoCount': video,
        'branchTotal': branch_total,
        'branchAttended': branch_attended,
        'latestDate': str(latest_date['d']) if latest_date and latest_date['d'] else ''
    })

# ═══════════════════════════════════════════
# CHANGE PASSWORD (authenticated user)
# ═══════════════════════════════════════════
@app.route('/api/auth/change-password', methods=['POST'])
def change_password():
    data = request.json or {}
    old_password = data.get('oldPassword') or ''
    new_password = data.get('newPassword') or ''

    if len(new_password) < 6:
        return jsonify({'ok': False, 'error': 'New password must be at least 6 characters.'}), 400

    me = session.get('user') or {}
    if not me.get('id'):
        return jsonify({'ok': False, 'error': 'You signed in with your personal link, so there is no password to change.'}), 400
    user = query("SELECT id, username, password FROM users WHERE id=%s", (me['id'],), one=True)
    if not user or not _password_matches(user, old_password):
        return jsonify({'ok': False, 'error': 'Current password is incorrect.'}), 403

    execute("UPDATE users SET password=%s WHERE id=%s", (_hash_password(new_password), user['id']))
    audit('CHANGE_PASSWORD', f"username={user['username']}")
    return jsonify({'ok': True})


# ═══════════════════════════════════════════
# SUPERHUMANE — children visible to parents
# ═══════════════════════════════════════════

@app.route('/api/my-children')
def my_children():
    """Return superhumane_details rows where father_uid or mother_uid matches the caller's UID."""
    uid = (request.args.get('uid') or '').strip()
    if not _is_admin_session():
        uid = (_session_member_uid() or '').strip()
        if not uid:
            return jsonify({'ok': True, 'children': []})
    if not uid:
        return jsonify({'ok': False, 'error': 'uid is required'}), 400

    rows = query(
        """
        SELECT *
        FROM superhumane_details
        WHERE father_uid = %s OR mother_uid = %s
        ORDER BY name
        """,
        (uid, uid)
    )
    children = []
    for r in (rows or []):
        d = dict(r)
        for k, v in d.items():
            if isinstance(v, (_dt.date, _dt.datetime)):
                d[k] = v.isoformat()
        children.append(d)
    return jsonify({'ok': True, 'children': children})


# Sant-Su fields a parent may change for their own child; identity and scheme fields stay admin-only.
CHILD_PARENT_EDITABLE = [
    ('address', 'Address', 'text'),
    ('father_name', 'Father Name', 'text'), ('father_contact', 'Father Contact', 'phone'),
    ('father_doi', 'Father DOI', 'date'),
    ('mother_name', 'Mother Name', 'text'), ('mother_contact', 'Mother Contact', 'phone'),
    ('mother_doi', 'Mother DOI', 'date'),
    ('grandfather_name', 'Grandfather Name', 'text'), ('grandfather_uid', 'Grandfather UID', 'text'),
    ('grandfather_contact', 'Grandfather Contact', 'phone'),
    ('grandmother_name', 'Grandmother Name', 'text'), ('grandmother_uid', 'Grandmother UID', 'text'),
    ('grandmother_contact', 'Grandmother Contact', 'phone'),
]


@app.route('/api/my-children/<uid>', methods=['PUT'])
def update_my_child(uid):
    parent_uid = (_session_member_uid() or '').strip()
    if not parent_uid:
        return jsonify({'ok': False, 'error': 'Your account is not linked to a member record.'}), 403
    child = query(
        "SELECT * FROM superhumane_details WHERE uid=%s AND (father_uid=%s OR mother_uid=%s)",
        (uid, parent_uid, parent_uid), one=True
    )
    if not child:
        audit('CHILD_EDIT_DENIED', f"child_uid={uid} parent_uid={parent_uid}")
        return jsonify({'ok': False, 'error': 'You can only edit your own children.'}), 403

    d = request.json or {}
    sets, vals, changed = [], [], []
    for col, label, kind in CHILD_PARENT_EDITABLE:
        if col not in d:
            continue
        new = str(d.get(col) or '').strip()
        if kind == 'phone' and new and not re.fullmatch(r'\d{10}', new):
            return jsonify({'ok': False, 'error': f'{label} must be exactly 10 digits.'}), 400
        if kind == 'date' and new and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', new):
            return jsonify({'ok': False, 'error': f'{label} is not a valid date.'}), 400
        old = child.get(col)
        old = str(old)[:10] if kind == 'date' and old else str(old or '').strip()
        if new == old:
            continue
        sets.append(f"{col}=%s")
        vals.append(new or None)
        changed.append(label)

    if not changed:
        return jsonify({'ok': True, 'changed': []})

    execute(f"UPDATE superhumane_details SET {', '.join(sets)} WHERE uid=%s", (*vals, uid))
    execute(
        "INSERT INTO member_edit_log (member_uid, member_name, edited_by, fields_changed, record_type) "
        "VALUES (%s,%s,%s,%s,'child')",
        (uid, child.get('name'), _caller_username(), ', '.join(changed))
    )
    audit('PARENT_EDIT_CHILD', f"child_uid={uid} parent_uid={parent_uid} fields={', '.join(changed)}")
    return jsonify({'ok': True, 'changed': changed})


@app.route('/api/all-superhumane')
def all_superhumane():
    """Return all superhumane_details rows (admin view); members get only their own children."""
    if _is_admin_session():
        rows = query("SELECT * FROM superhumane_details ORDER BY sno")
    else:
        own = _session_member_uid()
        rows = query(
            "SELECT * FROM superhumane_details WHERE father_uid=%s OR mother_uid=%s ORDER BY sno",
            (own, own)
        ) if own else []
    children = []
    for r in (rows or []):
        d = dict(r)
        for k, v in d.items():
            if isinstance(v, (_dt.date, _dt.datetime)):
                d[k] = v.isoformat()
        children.append(d)
    return jsonify({'ok': True, 'children': children})


@app.route('/api/superhumane', methods=['POST'])
def add_superhumane():
    import psycopg2
    d = request.json or {}
    uid  = (d.get('uid')  or '').strip()
    name = (d.get('name') or '').strip()
    if not uid:  return jsonify({'ok': False, 'error': 'UID is required.'}), 400
    if not name: return jsonify({'ok': False, 'error': 'Name is required.'}), 400
    or_none = lambda k: d.get(k) or None
    try:
        execute("""
            INSERT INTO superhumane_details
              (uid, name, member_type, gender, bsl, phase, branch, date_of_birth,
               form_check, uid_check, address, comments,
               father_name, father_uid, father_contact, father_doi,
               mother_name, mother_uid, mother_contact, mother_doi,
               grandfather_name, grandfather_uid, grandfather_contact,
               grandmother_name, grandmother_uid, grandmother_contact,
               date_entry_scheme, date_exit_scheme)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s, %s,%s,%s,%s, %s,%s,%s,%s, %s,%s,%s,%s, %s,%s,%s, %s,%s,%s, %s,%s)
        """, (
            uid, name, d.get('member_type'), d.get('gender'), d.get('bsl'),
            d.get('phase'), d.get('branch'), or_none('date_of_birth'),
            d.get('form_check'), d.get('uid_check'), d.get('address'), d.get('comments'),
            d.get('father_name'), d.get('father_uid'), d.get('father_contact'), or_none('father_doi'),
            d.get('mother_name'), d.get('mother_uid'), d.get('mother_contact'), or_none('mother_doi'),
            d.get('grandfather_name'), d.get('grandfather_uid'), d.get('grandfather_contact'),
            d.get('grandmother_name'), d.get('grandmother_uid'), d.get('grandmother_contact'),
            or_none('date_entry_scheme'), or_none('date_exit_scheme')
        ))
        audit('ADD_SUPERHUMANE', f"uid={uid} name={name}")
        return jsonify({'ok': True, 'uid': uid}), 201
    except psycopg2.errors.UniqueViolation:
        return jsonify({'ok': False, 'error': f"A Superhumane record with UID '{uid}' already exists."}), 409
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/api/superhumane/<uid>', methods=['PUT'])
def update_superhumane(uid):
    d = request.json or {}
    or_none = lambda k: d.get(k) or None

    # Status-only toggle: { exit: true } → set exit date; { exit: false } → clear it
    if set(d.keys()) <= {'exit'}:
        if d.get('exit'):
            execute("UPDATE superhumane_details SET date_exit_scheme=%s WHERE uid=%s",
                    (_dt.date.today().isoformat(), uid))
            audit('EXIT_SUPERHUMANE_SCHEME', f"uid={uid}")
        else:
            execute("UPDATE superhumane_details SET date_exit_scheme=NULL WHERE uid=%s", (uid,))
            audit('REACTIVATE_SUPERHUMANE', f"uid={uid}")
        return jsonify({'ok': True})

    # Full field update
    execute("""
        UPDATE superhumane_details SET
          name=%s, member_type=%s, gender=%s, bsl=%s, phase=%s, branch=%s,
          date_of_birth=%s, form_check=%s, uid_check=%s, address=%s, comments=%s,
          father_name=%s, father_uid=%s, father_contact=%s, father_doi=%s,
          mother_name=%s, mother_uid=%s, mother_contact=%s, mother_doi=%s,
          grandfather_name=%s, grandfather_uid=%s, grandfather_contact=%s,
          grandmother_name=%s, grandmother_uid=%s, grandmother_contact=%s,
          date_entry_scheme=%s, date_exit_scheme=%s
        WHERE uid=%s
    """, (
        d.get('name'), d.get('member_type'), d.get('gender'), d.get('bsl'),
        d.get('phase'), d.get('branch'), or_none('date_of_birth'),
        d.get('form_check'), d.get('uid_check'), d.get('address'), d.get('comments'),
        d.get('father_name'), d.get('father_uid'), d.get('father_contact'), or_none('father_doi'),
        d.get('mother_name'), d.get('mother_uid'), d.get('mother_contact'), or_none('mother_doi'),
        d.get('grandfather_name'), d.get('grandfather_uid'), d.get('grandfather_contact'),
        d.get('grandmother_name'), d.get('grandmother_uid'), d.get('grandmother_contact'),
        or_none('date_entry_scheme'), or_none('date_exit_scheme'),
        uid
    ))
    audit('EDIT_SUPERHUMANE', f"uid={uid} name={d.get('name','')}")
    return jsonify({'ok': True})


@app.route('/api/superhumane/upload', methods=['POST'])
def upload_superhumane():
    """Accept xlsx or csv, parse Superhumane sheet columns, and upsert into superhumane_details."""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided.'}), 400
    f = request.files['file']
    filename = f.filename.lower()
    
    try:
        all_raw = []
        headers = []
        
        if filename.endswith('.csv'):
            import csv, io
            text = f.read().decode('utf-8-sig')
            reader = csv.DictReader(io.StringIO(text))
            all_raw = list(reader)
            headers = list(reader.fieldnames or [])
        elif filename.endswith(('.xlsx', '.xlsm', '.xls')):
            import openpyxl, io
            wb = openpyxl.load_workbook(io.BytesIO(f.read()), data_only=True)
            
            # Try to find Superhumane sheet, or use active sheet
            ws = None
            for sheet_name in wb.sheetnames:
                if 'superhumane' in sheet_name.lower() or 'sant' in sheet_name.lower():
                    ws = wb[sheet_name]
                    break
            if ws is None:
                ws = wb.active
            
            all_rows = list(ws.iter_rows(values_only=True))
            if not all_rows:
                return jsonify({'ok': False, 'error': 'Empty workbook.'}), 400
            
            # Find header row (look for S.No., UID, Name pattern)
            header_row_idx = None
            for i, row in enumerate(all_rows[:10]):
                if row and any(cell is not None and str(cell).strip() for cell in row):
                    row_str = ' '.join(str(c or '').upper() for c in row)
                    if ('UID' in row_str or 'S.NO' in row_str or 'SNO' in row_str) and 'NAME' in row_str:
                        header_row_idx = i
                        break
            
            if header_row_idx is None:
                return jsonify({'ok': False, 'error': 'Could not find header row with UID/Name columns.'}), 400
            
            raw_headers = [str(h).strip() if h is not None else '' for h in all_rows[header_row_idx]]
            # Make headers unique by appending position for duplicates
            seen = {}
            headers = []
            for idx, h in enumerate(raw_headers):
                if h in seen:
                    seen[h] += 1
                    headers.append(f"{h}___{idx}")  # unique key: e.g. "UID___15"
                else:
                    seen[h] = 1
                    headers.append(h)
            all_raw = [dict(zip(headers, [c for c in row])) for row in all_rows[header_row_idx + 1:]]
        else:
            return jsonify({'ok': False, 'error': 'Unsupported file type. Use .xlsx or .csv'}), 400

        # Column mapping for Superhumane sheet
        # Excel headers → DB columns (handle duplicate column names like UID, Contact Number)
        def normalize(h):
            # Strip the unique suffix we added (e.g., "UID___15" -> "UID")
            base = h.split('___')[0] if '___' in h else h
            return base.upper().replace('\xa0', ' ').replace('\n', ' ').strip()
        
        # Build column mapping by position (since there are duplicate column names)
        col_map = {}
        uid_count = 0
        contact_count = 0
        doi_count = 0
        
        for idx, h in enumerate(headers):
            norm = normalize(h)
            if 'S.NO' in norm or 'SNO' in norm:
                col_map[h] = 'sno'
            elif norm == 'MEMBER TYPE':
                col_map[h] = 'member_type'
            elif norm == 'NAME' and 'FATHER' not in norm and 'MOTHER' not in norm and 'GRAND' not in norm:
                col_map[h] = 'name'
            elif 'FORM CHECK' in norm:
                col_map[h] = 'form_check'
            elif 'UID CHECK' in norm:
                col_map[h] = 'uid_check'
            elif norm == 'BSL':
                col_map[h] = 'bsl'
            elif norm in ('M/F', 'GENDER'):
                col_map[h] = 'gender'
            elif norm == 'COMMENTS':
                col_map[h] = 'comments'
            elif norm == 'UID':
                uid_count += 1
                if uid_count == 1:
                    col_map[h] = 'uid'
                elif uid_count == 2:
                    col_map[h] = 'father_uid'
                elif uid_count == 3:
                    col_map[h] = 'mother_uid'
            elif 'DOB' in norm or 'DATE OF BIRTH' in norm:
                col_map[h] = 'date_of_birth'
            elif norm == 'AGE':
                pass  # Skip age - computed field
            elif norm == 'PHASE':
                col_map[h] = 'phase'
            elif norm == 'BRANCH':
                col_map[h] = 'branch'
            # ── GRANDPARENT checks MUST come before PARENT checks ──
            elif 'GRAND' in norm and 'FATHER' in norm:
                if 'UID' in norm:
                    col_map[h] = 'grandfather_uid'
                elif 'CONTACT' in norm:
                    col_map[h] = 'grandfather_contact'
                else:
                    col_map[h] = 'grandfather_name'
            elif 'GRAND' in norm and 'MOTHER' in norm:
                if 'UID' in norm:
                    col_map[h] = 'grandmother_uid'
                elif 'CONTACT' in norm:
                    col_map[h] = 'grandmother_contact'
                else:
                    col_map[h] = 'grandmother_name'
            # ── PARENT checks ──
            elif 'FATHER' in norm and 'NAME' in norm:
                col_map[h] = 'father_name'
            elif 'MOTHER' in norm and 'NAME' in norm:
                col_map[h] = 'mother_name'
            elif 'CONTACT' in norm:
                contact_count += 1
                if contact_count == 1:
                    col_map[h] = 'father_contact'
                elif contact_count == 2:
                    col_map[h] = 'mother_contact'
                # Note: grandparent contacts handled above
            elif 'DOI' in norm or 'DOR' in norm:
                doi_count += 1
                if doi_count == 1:
                    col_map[h] = 'father_doi'
                elif doi_count == 2:
                    col_map[h] = 'mother_doi'
            elif norm == 'ADDRESS':
                col_map[h] = 'address'
            elif 'ENTRY' in norm and 'SCHEME' in norm:
                col_map[h] = 'date_entry_scheme'
            elif 'EXIT' in norm and 'SCHEME' in norm:
                col_map[h] = 'date_exit_scheme'

        DATE_COLS = {'date_of_birth', 'father_doi', 'mother_doi', 'date_entry_scheme', 'date_exit_scheme'}

        def parse_date(val):
            if val is None:
                return None
            if isinstance(val, (_dt.date, _dt.datetime)):
                return val if isinstance(val, _dt.date) else val.date()
            s = str(val).strip()
            if not s or s.lower() in ('none', 'null', 'nat', ''):
                return None
            for fmt in ('%d-%m-%Y', '%d/%m/%Y', '%Y-%m-%d', '%m/%d/%Y', '%d-%b-%Y'):
                try:
                    return _dt.datetime.strptime(s, fmt).date()
                except ValueError:
                    pass
            try:
                serial = float(s)
                if 1 < serial < 100000:
                    return (_dt.datetime(1899, 12, 30) + _dt.timedelta(days=int(serial))).date()
            except:
                pass
            return None

        def clean_val(val, db_col):
            if val is None:
                return None
            if db_col == 'sno' or db_col == 'phase':
                try:
                    return int(float(val))
                except:
                    return None
            if db_col in DATE_COLS:
                return parse_date(val)
            if db_col == 'gender':
                v = str(val).strip().upper()
                return 'M' if v in ('M', 'MALE') else 'F' if v in ('F', 'FEMALE') else v[:1] if v else None
            s = str(val).replace('\xa0', ' ').strip()
            return s if s and s.lower() not in ('none', 'null') else None

        # Process rows
        parsed_rows = []
        for row in all_raw:
            row_data = {}
            uid_val = None
            for excel_h, db_col in col_map.items():
                val = row.get(excel_h)
                cleaned = clean_val(val, db_col)
                if db_col == 'uid':
                    uid_val = cleaned
                row_data[db_col] = cleaned
            
            if uid_val:
                parsed_rows.append(row_data)

        if not parsed_rows:
            return jsonify({'ok': False, 'error': 'No valid data rows with UID found.'}), 400

        # Upsert into superhumane_details
        from db import get_conn
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM superhumane_details")
                before = cur.fetchone()[0]

                for row_data in parsed_rows:
                    cols = list(row_data.keys())
                    vals = [row_data[c] for c in cols]
                    set_clause = ', '.join(f"{c}=EXCLUDED.{c}" for c in cols if c != 'uid')
                    sql = f"""
                        INSERT INTO superhumane_details ({', '.join(cols)})
                        VALUES ({', '.join(['%s'] * len(cols))})
                        ON CONFLICT (uid) DO UPDATE SET {set_clause}
                    """
                    cur.execute(sql, vals)

                cur.execute("SELECT count(*) FROM superhumane_details")
                after = cur.fetchone()[0]
            conn.commit()
            inserted = after - before
            updated = len(parsed_rows) - inserted
            audit('UPLOAD_SUPERHUMANE', f"file={f.filename} new={inserted} updated={updated} total={len(parsed_rows)}")
            return jsonify({
                'ok': True,
                'count': len(parsed_rows),
                'inserted': inserted,
                'updated': updated,
                'columns_found': list(col_map.values())
            }), 201
        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


# ═══════════════════════════════════════════
# MEMBERS UPLOAD (Excel/CSV)
# ═══════════════════════════════════════════
@app.route('/api/members/upload', methods=['POST'])
def upload_members():
    """Accept xlsx or csv, parse all columns dynamically, and upsert into member_details.
    For Excel files with multiple sheets, use ?sheets=FormA,Jigyasus to select specific sheets.
    If no sheets param, processes all sheets that have member-like data (UID column).
    """
    if 'file' not in request.files:
        return jsonify({'ok': False, 'error': 'No file provided.'}), 400
    f = request.files['file']
    filename = f.filename.lower()
    selected_sheets = request.args.get('sheets', '').split(',') if request.args.get('sheets') else None
    
    try:
        all_raw = []  # Combined rows from all sheets
        all_headers = set()
        sheets_processed = []
        
        if filename.endswith('.csv'):
            import csv, io
            text = f.read().decode('utf-8-sig')
            reader = csv.DictReader(io.StringIO(text))
            all_raw = list(reader)
            all_headers = set(reader.fieldnames or [])
            sheets_processed = ['CSV']
        elif filename.endswith(('.xlsx', '.xlsm', '.xls')):
            import openpyxl, io
            file_bytes = f.read()
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
            
            # Determine which sheets to process
            sheets_to_process = []
            for sheet_name in wb.sheetnames:
                # Skip sheets that are clearly not member data
                lower_name = sheet_name.lower()
                if lower_name in ('data', 'lookup', 'reference', 'sheet1', 'superhumane', 'sant-su', 'santsu'):
                    continue
                # If user specified sheets, only process those
                if selected_sheets and sheet_name not in selected_sheets:
                    continue
                sheets_to_process.append(sheet_name)
            
            # If no sheets selected and none auto-detected, try all sheets
            if not sheets_to_process:
                sheets_to_process = wb.sheetnames
            
            for sheet_name in sheets_to_process:
                ws = wb[sheet_name]
                all_rows = list(ws.iter_rows(values_only=True))
                if not all_rows:
                    continue
                
                # Find header row (first row with UID/Name columns)
                header_row_idx = None
                for i, row in enumerate(all_rows[:10]):  # Check first 10 rows
                    if row and any(cell is not None and str(cell).strip() for cell in row):
                        row_str = ' '.join(str(c or '').upper() for c in row)
                        if 'UID' in row_str and ('NAME' in row_str or 'SL' in row_str):
                            header_row_idx = i
                            break
                
                if header_row_idx is None:
                    continue  # Skip sheets without proper headers
                
                headers = [str(h).strip() if h is not None else '' for h in all_rows[header_row_idx]]
                all_headers.update(headers)
                
                # Add rows from this sheet
                for row in all_rows[header_row_idx + 1:]:
                    row_dict = dict(zip(headers, [c for c in row]))
                    # Add sheet name as a reference
                    row_dict['_source_sheet'] = sheet_name
                    all_raw.append(row_dict)
                
                sheets_processed.append(f"{sheet_name} ({len(all_rows) - header_row_idx - 1} rows)")
            
            if not sheets_processed:
                return jsonify({'ok': False, 'error': 'No valid sheets found with member data (need UID column).'}), 400
        else:
            return jsonify({'ok': False, 'error': 'Unsupported file type. Use .xlsx or .csv'}), 400
        
        headers = list(all_headers)

        # Column name mapping: Excel header variations → DB column name
        COLUMN_MAP = {
            'SL': 'sl',
            'UID': 'uid',
            'NAME': 'name',
            'DATE OF INITIATION': 'date_of_initiation',
            'BSL': 'bsl',
            'DATE OF BIRTH': 'date_of_birth',
            'DATE OF REGISTRATION (JIGYASU)': 'date_of_registration_jigyasu',
            'DATE OF REGISTRATION JIGYASU': 'date_of_registration_jigyasu',
            'DATE OF FIRST INITIATION': 'date_of_first_initiation',
            'DATE OF SECOND INITIATION': 'date_of_second_initiation',
            'CASTE': 'caste',
            'NATIONALITY': 'nationality',
            'QUALIFICATION': 'qualification',
            'OCCUPATION': 'occupation',
            'DESIGNATION': 'designation',
            'ORGANIZATION': 'organization',
            'PROFESSION': 'profession',
            'ADDRESS LINE1': 'address_line1',
            'ADDRESS LINE 1': 'address_line1',
            'ADDRESS LINE2': 'address_line2',
            'ADDRESS LINE 2': 'address_line2',
            'ADDRESS LINE3': 'address_line3',
            'ADDRESS LINE 3': 'address_line3',
            'CITY': 'city',
            'PINCODE': 'pincode',
            'STATE': 'state',
            'COUNTRY': 'country',
            'SN/EXT': 'sn_ext',
            'SN_EXT': 'sn_ext',
            'ASHRAM': 'ashram',
            'EMAIL-1': 'email1',
            'EMAIL1': 'email1',
            'EMAIL 1': 'email1',
            'EMAIL-2': 'email2',
            'EMAIL2': 'email2',
            'EMAIL 2': 'email2',
            'MOBILE-1': 'mobile1',
            'MOBILE1': 'mobile1',
            'MOBILE 1': 'mobile1',
            'MOBILE-2': 'mobile2',
            'MOBILE2': 'mobile2',
            'MOBILE 2': 'mobile2',
            'LANDLINE': 'landline',
            'OFFICE PHONE': 'office_phone',
            'BLOOD GROUP': 'blood_group',
            'BRANCH I. CARD RECEIVED': 'branch_id_card_received',
            'BRANCH ID CARD RECEIVED': 'branch_id_card_received',
            'BRANCH I CARD RECEIVED': 'branch_id_card_received',
            'FATHER TITLE': 'father_title',
            'FATHER FIRST NAME': 'father_first_name',
            'FATHER MIDDLE NAME': 'father_middle_name',
            'FATHER LAST NAME': 'father_last_name',
            'FATHER BRANCH': 'father_branch',
            'FATHER BSLNO': 'father_bslno',
            'FATHER BSL': 'father_bslno',
            'FATHER UID': 'father_uid',
            'FATHER DOI': 'father_doi',
            'FATHER PHONE NO.': 'father_phone',
            'FATHER PHONE': 'father_phone',
            'FATHER CITY': 'father_city',
            'FATHER STATE': 'father_state',
            'MOTHER TITLE': 'mother_title',
            'MOTHER FIRST NAME': 'mother_first_name',
            'MOTHER MIDDLE NAME': 'mother_middle_name',
            'MOTHER LAST NAME': 'mother_last_name',
            'MOTHER BRANCH': 'mother_branch',
            'MOTHER BSLNO': 'mother_bslno',
            'MOTHER BSL': 'mother_bslno',
            'MOTHER UID': 'mother_uid',
            'MOTHER DOI': 'mother_doi',
            'MOTHER PHONE NO.': 'mother_phone',
            'MOTHER PHONE': 'mother_phone',
            'MOTHER CITY': 'mother_city',
            'MOTHER STATE': 'mother_state',
            'SPOUSE TITLE': 'spouse_title',
            'SPOUSE FIRST NAME': 'spouse_first_name',
            'SPOUSE MIDDLE NAME': 'spouse_middle_name',
            'SPOUSE LAST NAME': 'spouse_last_name',
            'SPOUSE BRANCH': 'spouse_branch',
            'SPOUSE BSLNO': 'spouse_bslno',
            'SPOUSE BSL': 'spouse_bslno',
            'SPOUSE UID': 'spouse_uid',
            'SPOUSE DOI': 'spouse_doi',
            'SPOUSE PHONE NO.': 'spouse_phone',
            'SPOUSE PHONE': 'spouse_phone',
            'SPOUSE CITY': 'spouse_city',
            'SPOUSE STATE': 'spouse_state',
            'MAHILA ASSOCIATION MEMBER': 'mahila_association_member',
            'YOUTH MEMBER': 'youth_member',
            'ASSOCIATE YOUTH MEMBER': 'associate_youth_member',
            'JUNIOR PRE INITIATE MEMBER': 'junior_pre_initiate_member',
            'SENIOR PRE INITIATE MEMBER': 'senior_pre_initiate_member',
            'CRC MEMBER': 'crc_member',
            'CCA MEMBER': 'cca_member',
            'SANT-SU MEMBER': 'sant_su_member',
            'SANT SU MEMBER': 'sant_su_member',
            'NEE (FIRST NAME)': 'nee_first_name',
            'NEE FIRST NAME': 'nee_first_name',
            'NEE (MIDDLE NAME)': 'nee_middle_name',
            'NEE MIDDLE NAME': 'nee_middle_name',
            'NEE (LAST NAME)': 'nee_last_name',
            'NEE LAST NAME': 'nee_last_name',
            'REF-1 (NAME)': 'ref1_name',
            'REF-1 NAME': 'ref1_name',
            'REF1 NAME': 'ref1_name',
            'REF-1 (ADDRESS)': 'ref1_address',
            'REF-1 ADDRESS': 'ref1_address',
            'REF1 ADDRESS': 'ref1_address',
            'REF-1 (E-MAIL)': 'ref1_email',
            'REF-1 EMAIL': 'ref1_email',
            'REF1 EMAIL': 'ref1_email',
            'REF-1 (MOBILE/PHONE)': 'ref1_phone',
            'REF-1 PHONE': 'ref1_phone',
            'REF1 PHONE': 'ref1_phone',
            'REF-1 (BRANCH NAME)': 'ref1_branch',
            'REF-1 BRANCH': 'ref1_branch',
            'REF1 BRANCH': 'ref1_branch',
            'REF-1 (RELATION)': 'ref1_relation',
            'REF-1 RELATION': 'ref1_relation',
            'REF1 RELATION': 'ref1_relation',
            'REF-2 (NAME)': 'ref2_name',
            'REF-2 NAME': 'ref2_name',
            'REF2 NAME': 'ref2_name',
            'REF-2 (ADDRESS)': 'ref2_address',
            'REF-2 ADDRESS': 'ref2_address',
            'REF2 ADDRESS': 'ref2_address',
            'REF-3 (E-MAIL)': 'ref2_email',
            'REF-2 (E-MAIL)': 'ref2_email',
            'REF-2 EMAIL': 'ref2_email',
            'REF2 EMAIL': 'ref2_email',
            'REF-4 (MOBILE/PHONE)': 'ref2_phone',
            'REF-2 (MOBILE/PHONE)': 'ref2_phone',
            'REF-2 PHONE': 'ref2_phone',
            'REF2 PHONE': 'ref2_phone',
            'REF-5 (BRANCH NAME)': 'ref2_branch',
            'REF-2 (BRANCH NAME)': 'ref2_branch',
            'REF-2 BRANCH': 'ref2_branch',
            'REF2 BRANCH': 'ref2_branch',
            'REF-6 (RELATION)': 'ref2_relation',
            'REF-2 (RELATION)': 'ref2_relation',
            'REF-2 RELATION': 'ref2_relation',
            'REF2 RELATION': 'ref2_relation',
            'DOR (YOUTH)': 'dor_youth',
            'DOR YOUTH': 'dor_youth',
            'DATE OF INITIATION (FOR NEW INITIATE)': 'date_of_initiation_new',
            'DATE OF INITIATION NEW': 'date_of_initiation_new',
            'DATE OF TRANSFER IN': 'date_transfer_in',
            'TRANSFER FROM (BRANCH)': 'transfer_from_branch',
            'TRANSFER FROM BRANCH': 'transfer_from_branch',
            'DATE OF TRANSFER OUT': 'date_transfer_out',
            'TRANSFER TO (BRANCH)': 'transfer_to_branch',
            'TRANSFER TO BRANCH': 'transfer_to_branch',
            'DATE OF EXPIRE': 'date_of_expire',
            'RECORD STATUS': 'record_status',
            'PROFESSION CODE': 'profession_code',
            'COMMUNICATION GRID CODE': 'communication_grid_code',
            'CATEGORY': 'category',
            'GENDER': 'gender',
            'MARITAL STATUS': 'marital_status',
            'PREVIOUS BRANCH': 'previous_branch',
        }

        DATE_COLUMNS = {
            'date_of_initiation', 'date_of_birth', 'date_of_registration_jigyasu',
            'date_of_first_initiation', 'date_of_second_initiation',
            'father_doi', 'mother_doi', 'spouse_doi',
            'dor_youth', 'date_of_initiation_new',
            'date_transfer_in', 'date_transfer_out', 'date_of_expire',
        }

        def normalize_header(h):
            return h.upper().replace('\xa0', ' ').replace('_', ' ').strip()

        def parse_date(val):
            if val is None:
                return None
            if isinstance(val, (_dt.date, _dt.datetime)):
                return val if isinstance(val, _dt.date) else val.date()
            s = str(val).strip()
            if not s or s.lower() in ('none', 'null', 'nat', ''):
                return None
            for fmt in ('%d-%m-%Y', '%d/%m/%Y', '%Y-%m-%d', '%m/%d/%Y', '%d-%b-%Y', '%d %b %Y'):
                try:
                    return _dt.datetime.strptime(s, fmt).date()
                except ValueError:
                    pass
            # Try parsing as Excel serial date
            try:
                serial = float(s)
                if 1 < serial < 100000:
                    return (_dt.datetime(1899, 12, 30) + _dt.timedelta(days=int(serial))).date()
            except (ValueError, TypeError):
                pass
            return None

        def clean_value(val, db_col):
            if val is None:
                return None
            if db_col == 'sl':
                try:
                    return int(float(val))
                except (TypeError, ValueError):
                    return None
            if db_col in DATE_COLUMNS:
                return parse_date(val)
            s = str(val).replace('\xa0', ' ').strip() if not isinstance(val, str) else val.replace('\xa0', ' ').strip()
            return s if s and s.lower() not in ('none', 'null') else None

        # Map Excel headers to DB columns
        header_to_db = {}
        for h in headers:
            norm = normalize_header(h)
            if norm in COLUMN_MAP:
                header_to_db[h] = COLUMN_MAP[norm]

        if 'uid' not in header_to_db.values():
            # Try to find UID column more loosely
            for h in headers:
                if 'UID' in h.upper():
                    header_to_db[h] = 'uid'
                    break

        if 'uid' not in header_to_db.values():
            return jsonify({'ok': False, 'error': 'Could not find UID column in the file. Headers found: ' + ', '.join(headers[:20])}), 400

        # Process rows from all sheets
        parsed_rows = []
        for row in all_raw:
            row_data = {}
            uid_val = None
            for excel_h, db_col in header_to_db.items():
                val = row.get(excel_h)
                cleaned = clean_value(val, db_col)
                if db_col == 'uid':
                    uid_val = cleaned
                row_data[db_col] = cleaned
            
            # Skip empty rows (no UID)
            if uid_val:
                # Set default record_status if not provided
                if 'record_status' not in row_data or not row_data['record_status']:
                    row_data['record_status'] = 'Activated'
                # Mandatory Form A text columns: blank/None → 'N/A' (enforced NOT NULL in schema)
                for c in MANDATORY_NA_COLUMNS:
                    if c in row_data and not row_data[c]:
                        row_data[c] = 'N/A'
                parsed_rows.append(row_data)

        if not parsed_rows:
            return jsonify({'ok': False, 'error': 'No valid data rows with UID found.'}), 400

        # Upsert into member_details
        from db import get_conn
        import psycopg2.extras
        conn = get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM member_details")
                before = cur.fetchone()[0]

                for row_data in parsed_rows:
                    cols = list(row_data.keys())
                    vals = [row_data[c] for c in cols]
                    # Upsert: INSERT ... ON CONFLICT (uid) DO UPDATE
                    set_clause = ', '.join(f"{c}=EXCLUDED.{c}" for c in cols if c != 'uid')
                    sql = f"""
                        INSERT INTO member_details ({', '.join(cols)})
                        VALUES ({', '.join(['%s'] * len(cols))})
                        ON CONFLICT (uid) DO UPDATE SET {set_clause}
                    """
                    cur.execute(sql, vals)

                cur.execute("SELECT count(*) FROM member_details")
                after = cur.fetchone()[0]
            conn.commit()
            inserted = after - before
            updated = len(parsed_rows) - inserted
            audit('UPLOAD_MEMBERS', f"file={f.filename} sheets={sheets_processed} new={inserted} updated={updated} total={len(parsed_rows)}")
            return jsonify({
                'ok': True,
                'count': len(parsed_rows),
                'inserted': inserted,
                'updated': updated,
                'sheets_processed': sheets_processed,
                'columns_found': list(header_to_db.values())
            }), 201
        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'ok': False, 'error': str(e)}), 500


if __name__ == '__main__':
    # Run schema + seed on first start
    from db import get_conn
    import seed as seed_module

    print("Setting up database...")
    conn = get_conn()
    cur = conn.cursor()
    with open(os.path.join(os.path.dirname(__file__), 'schema.sql'), encoding='utf-8') as f:
        sql = f.read()
    # Run the whole script at once so dollar-quoted blocks (DO $$ ... $$) stay intact
    cur.execute(sql)
    conn.commit()
    cur.close()
    conn.close()

    print("Seeding data...")
    seed_module.seed()

    print("Starting server on http://localhost:5001")
    # Local dev runs on plain http, where browsers drop Secure cookies.
    app.config['SESSION_COOKIE_SECURE'] = os.environ.get('SESSION_COOKIE_SECURE', '0') != '0'
    app.run(host='0.0.0.0', port=5001, debug=True)
