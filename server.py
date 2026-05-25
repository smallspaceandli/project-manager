import os
import json
import subprocess
import socket
from flask import Flask, Blueprint, render_template, request, jsonify
from urllib.parse import urlparse

app = Flask(__name__)

# ---------- 蓝图：统一前缀 /project-manager ----------
bp = Blueprint('pm', __name__, url_prefix='/project-manager')

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PID_DIR = os.path.join(BASE_DIR, "pids")
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(PID_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# 鉴权配置：从环境变量读取逗号分隔的 token 列表
AUTH_TOKEN_LIST = os.getenv("AUTH_LIST", "")
SERVER_PORT = int(os.getenv("SERVER_PORT", 8081))

SELF_NAME = "Project-Manager"
# 记录自身 PID
with open(os.path.join(PID_DIR, f"{SELF_NAME}.pid"), "w") as f:
    f.write(str(os.getpid()))

# ---------- 辅助函数 ----------
def load_projects():
    projects_path = os.path.join(BASE_DIR, "projects.json")
    if not os.path.exists(projects_path):
        # 如果文件不存在，返回空列表或抛异常，这里为了调试返回空
        return []
    with open(projects_path, encoding="utf-8") as f:
        return json.load(f)

def get_pid_file(name):
    return os.path.join(PID_DIR, f"{name}.pid")

def read_pid(name):
    pid_file = get_pid_file(name)
    if os.path.exists(pid_file):
        with open(pid_file) as f:
            return int(f.read().strip())
    return None

def write_pid(name, pid):
    with open(get_pid_file(name), "w") as f:
        f.write(str(pid))

def remove_pid(name):
    pid_file = get_pid_file(name)
    if os.path.exists(pid_file):
        os.remove(pid_file)

def is_running(project):
    web_url = project.get("web-url", "")
    host, port = parse_web_url(web_url)
    if not port:
        return False
    return is_port_in_use(host, port)

def is_port_in_use(host, port):
    if not port:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        try:
            s.connect((host, port))
            return True
        except (ConnectionRefusedError, OSError):
            return False

def parse_web_url(web_url):
    if not web_url:
        return None, None
    try:
        parsed = urlparse(web_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port
        return host, port
    except Exception:
        return None, None

def check_auth(token):
    # 如果没有配置任何 token，则不鉴权（方便测试）
    if not AUTH_TOKEN_LIST:
        return True
    if token in AUTH_TOKEN_LIST:
        return True
    else:
        return False

# ---------- 全局鉴权（对所有请求，包括蓝图中的路由）----------
@app.before_request
def before_request():
    # 注意：Flask 蓝图也会经过此 before_request
    token = request.args.get("token", "")
    if not check_auth(token):
        return "Unauthorized", 401

# ---------- 蓝图路由 ----------
@bp.route("/index")
def index():
    # 确保 templates/index.html 存在
    return render_template("index.html", projects=load_projects())

@bp.route("/api/status")
def status():
    projects = load_projects()
    for p in projects:
        p["running"] = is_running(p)
    return jsonify(projects)

@bp.route("/api/start/<name>")
def start_project(name):
    if name == SELF_NAME:
        return jsonify({"error": "Cannot start self"}), 400
    projects = load_projects()
    proj = next((p for p in projects if p["name"] == name), None)
    if not proj:
        return jsonify({"error": "Project not found"}), 404
    if is_running(proj):
        return jsonify({"msg": f"{name} already running"})
    try:
        log_file = open(os.path.join(LOG_DIR, f"{name}.log"), "a", encoding="utf-8")
        subprocess.Popen(
            proj["start_cmd"],
            cwd=proj["path"],
            shell=True,
            stdout=log_file,
            stderr=log_file,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
        )
        return jsonify({"msg": f"{name} start command executed"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@bp.route("/api/stop/<name>")
def stop_project(name):
    projects = load_projects()
    proj = next((p for p in projects if p["name"] == name), None)
    if not proj:
        return jsonify({"error": "Project not found"}), 404
    if name == SELF_NAME:
        os._exit(0)
    try:
        web_url = proj.get("web-url", "")
        host, port = parse_web_url(web_url)
        if port:
            import time
            time.sleep(1)
            if is_port_in_use(host, port):
                if os.name == "nt":
                    subprocess.run(
                        f'for /f "tokens=5" %a in (\'netstat -ano ^| findstr :{port} ^| findstr LISTENING\') do taskkill /PID %a /T /F',
                        shell=True,
                    )
                else:
                    subprocess.run(f"fuser -k {port}/tcp", shell=True)
        return jsonify({"msg": f"{name} stopped"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@bp.route("/api/shutdown")
def shutdown_self():
    remove_pid(SELF_NAME)
    os._exit(0)

# 注册蓝图
app.register_blueprint(bp)

if __name__ == "__main__":
    # 注意：模板文件夹必须存在，且包含 index.html
    app.run(host="127.0.0.1", port=SERVER_PORT, debug=False)