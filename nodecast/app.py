import os
import sys
import time
import socket
import random
import atexit
from flask import Flask, request, jsonify, render_template, send_from_directory, session
from werkzeug.utils import secure_filename
from werkzeug.exceptions import RequestEntityTooLarge

from cleanup import start_cleanup_daemon, wipe_all_files, FILE_TTL_SECONDS
from dns_server import start_dns_thread, get_local_ip


def resource_path(relative_path: str) -> str:
    """Resolves asset paths cleanly both in development and inside a PyInstaller executable."""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath(os.path.dirname(__file__)))
    return os.path.join(base_path, relative_path)


def get_all_host_ips(primary_ip: str) -> set:
    """Collects all local IP addresses assigned to the host machine."""
    ips = {"127.0.0.1", "::1", primary_ip}
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None):
            ips.add(info[4][0])
    except Exception:
        pass
    return ips


app = Flask(
    __name__,
    template_folder=resource_path("templates"),
    static_folder=resource_path("static"),
)
app.secret_key = os.urandom(32)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB strict upload cap

RUNTIME_DIR = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.abspath(os.path.dirname(__file__))
)
UPLOAD_DIR = os.path.join(RUNTIME_DIR, "temp_workspace")

PRIMARY_HOST_IP = get_local_ip()
HOST_IPS = {"127.0.0.1", "::1"}

# Session security & volatile RAM state
ROOM_PIN = os.environ.get("NODECAST_PIN", f"{random.randint(0, 9999):04d}")
MAX_PIN_ATTEMPTS = 5
session_locked = False
failed_attempts = {}  # client_ip -> failed count
clipboard_state = {
    "text": "# NodeCast Unified Developer Clipboard\n# Paste commands, logs, or snippets here to sync across the lab.",
    "version": 1,
    "updated_at": time.time(),
}


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def is_host_request() -> bool:
    """Returns True only if the HTTP request originates directly from the host machine."""
    if request.headers.get("X-Forwarded-For"):
        return False
    return (request.remote_addr or "") in HOST_IPS


def is_authenticated() -> bool:
    return session.get("authenticated") is True


def check_workspace_access():
    """Validates authentication and ensures non-host clients are blocked if the room is locked."""
    if not is_authenticated():
        return jsonify({"error": "Unauthorized. Valid 4-digit PIN required."}), 401
    if session_locked and not is_host_request():
        session.clear()
        return jsonify({
            "error": "This session has been locked by the host.",
            "session_locked": True,
        }), 423
    return None


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    return jsonify({"error": "File exceeds the 50 MB workspace limit."}), 413


@app.route("/")
def index():
    host = is_host_request()
    auth = is_authenticated() and (not session_locked or host)
    return render_template(
        "index.html",
        authenticated=auth,
        is_host=host,
        session_locked=session_locked,
    )


@app.route("/api/auth", methods=["POST"])
def authenticate():
    host = is_host_request()

    if session_locked and not host:
        return jsonify({
            "error": "Session is currently locked by the host.",
            "session_locked": True,
        }), 423

    client_ip = get_client_ip()
    attempts = failed_attempts.get(client_ip, 0)

    if attempts >= MAX_PIN_ATTEMPTS:
        return jsonify({
            "error": "Access locked after 5 failed PIN attempts.",
            "locked": True,
            "attempts_remaining": 0,
        }), 403

    payload = request.get_json(silent=True) or {}
    submitted_pin = str(payload.get("pin", "")).strip()

    if submitted_pin == ROOM_PIN:
        failed_attempts[client_ip] = 0
        session["authenticated"] = True
        return jsonify({
            "status": "authenticated",
            "is_host": host,
            "session_locked": session_locked,
        })

    attempts += 1
    failed_attempts[client_ip] = attempts
    remaining = max(0, MAX_PIN_ATTEMPTS - attempts)

    if remaining == 0:
        return jsonify({
            "error": "Invalid PIN. Maximum attempts reached — access locked.",
            "locked": True,
            "attempts_remaining": 0,
        }), 403

    return jsonify({
        "error": f"Invalid PIN. {remaining} attempt(s) remaining.",
        "locked": False,
        "attempts_remaining": remaining,
    }), 401


@app.route("/api/session/lock", methods=["POST"])
def toggle_session_lock():
    global session_locked
    if not is_authenticated():
        return jsonify({"error": "Unauthorized."}), 401
    if not is_host_request():
        return jsonify({"error": "Only the session host can lock or unlock the workspace."}), 403

    payload = request.get_json(silent=True) or {}
    if "locked" in payload:
        session_locked = bool(payload["locked"])
    else:
        session_locked = not session_locked

    return jsonify({
        "status": "updated",
        "session_locked": session_locked,
    })


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"status": "logged_out"})


@app.route("/api/clipboard", methods=["GET", "POST"])
def clipboard():
    denied = check_workspace_access()
    if denied:
        return denied

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        new_text = str(payload.get("text", ""))
        clipboard_state["text"] = new_text
        clipboard_state["version"] += 1
        clipboard_state["updated_at"] = time.time()

    response_data = dict(clipboard_state)
    response_data["session_locked"] = session_locked
    response_data["is_host"] = is_host_request()
    return jsonify(response_data)


@app.route("/api/files", methods=["GET", "POST"])
def files():
    denied = check_workspace_access()
    if denied:
        return denied

    if request.method == "POST":
        if "file" not in request.files:
            return jsonify({"error": "No file part in request."}), 400
        uploaded = request.files["file"]
        if not uploaded or not uploaded.filename:
            return jsonify({"error": "No file selected."}), 400

        safe_name = secure_filename(uploaded.filename)
        if not safe_name:
            safe_name = f"upload_{int(time.time())}"

        dest_path = os.path.join(UPLOAD_DIR, safe_name)
        uploaded.save(dest_path)
        os.utime(dest_path, None)
        return jsonify({"status": "uploaded", "filename": safe_name})

    now = time.time()
    file_list = []
    for fname in sorted(os.listdir(UPLOAD_DIR)):
        fpath = os.path.join(UPLOAD_DIR, fname)
        if os.path.isfile(fpath):
            age = now - os.path.getmtime(fpath)
            remaining = max(0, int(FILE_TTL_SECONDS - age))
            if remaining > 0:
                file_list.append({
                    "name": fname,
                    "size_bytes": os.path.getsize(fpath),
                    "expires_in_seconds": remaining,
                })

    return jsonify({
        "files": file_list,
        "session_locked": session_locked,
        "is_host": is_host_request(),
    })


@app.route("/api/files/<path:filename>", methods=["GET"])
def download_file(filename: str):
    denied = check_workspace_access()
    if denied:
        return denied

    safe_name = secure_filename(filename)
    return send_from_directory(UPLOAD_DIR, safe_name, as_attachment=True)


if __name__ == "__main__":
    start_cleanup_daemon(UPLOAD_DIR)
    atexit.register(wipe_all_files, UPLOAD_DIR)
    dns_active, _ = start_dns_thread("nodecast.local", PRIMARY_HOST_IP, port=53)

    print("=" * 56)
    print("  NODECAST: Subnet-Scoped Distributed Lab Workspace")
    print("=" * 56)
    print(f"  Host LAN IP   : {PRIMARY_HOST_IP}")
    print(f"  Local URL     : http://{PRIMARY_HOST_IP}:5000")
    if dns_active:
        print("  Custom DNS    : http://nodecast.local:5000 (UDP 53 Active)")
    else:
        print("  Custom DNS    : Inactive (Run as Admin/sudo to enable port 53)")
    print(f"  ROOM PIN      : {ROOM_PIN}")
    print("=" * 56)

    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)