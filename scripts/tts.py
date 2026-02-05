import requests
import json
import os
import subprocess
import time
import atexit
import sys
import socket

# ================= Configuration =================
# 动态 Base URL，稍后根据连接模式决定
CURRENT_BASE_URL = None 

# Ports
REMOTE_PORT = 9880
LOCAL_SERVICE_PORT = 9880  # 本地运行 api_v2.py 的端口
SSH_LOCAL_PORT = 9881      # SSH 隧道映射到本地的端口 (避免冲突)

SSH_HOST = "wsl01"

# Paths
GPT_MODEL_PATH = "TTS-KurisuMakise/牧懒红莉栖-e15.ckpt"
SOVITS_MODEL_PATH = "TTS-KurisuMakise/牧懒红莉栖_e4_s972.pth"
REF_AUDIO_PATH = "TTS-KurisuMakise/WAV/crs_0510.WAV_0000000000_0000261440.wav"
PROMPT_TEXT = "そもそも、この小さな电子レンジの中で、ビッグバンに匹敌するエネルギーが発生していると定义するのは无理があるわ。"
PROMPT_LANG = "ja"

# Local Fallback Env
LOCAL_WORK_DIR = os.path.expanduser("~/GPT-SoVITS")
CONDA_ENV_NAME = "GPTSoVits"

verbose = 0

# ================= Process Management =================
ssh_process = None
local_process = None

def cleanup_processes():
    """清理所有子进程"""
    global ssh_process, local_process
    
    if ssh_process and ssh_process.poll() is None:
        if (verbose): print("(i) Closing SSH tunnel...")
        ssh_process.terminate()
        try:
            ssh_process.wait(timeout=1)
        except:
            ssh_process.kill()

    if local_process and local_process.poll() is None:
        if (verbose): print("(i) Stopping local subprocess...")
        local_process.terminate()
        try:
            local_process.wait(timeout=2)
        except:
            local_process.kill()

atexit.register(cleanup_processes)

def check_port_open(port):
    """简单的端口物理连通性检查"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(('127.0.0.1', port)) == 0

def check_api_health(port, timeout=1):
    """检查 API 是否真的能响应 HTTP 请求"""
    url = f"http://127.0.0.1:{port}/set_gpt_weights?weights_path={GPT_MODEL_PATH}" # 使用具体路径测试更准确
    try:
        # 只要能连上，哪怕返回 400 也是服务活着
        requests.get(url, timeout=timeout) 
        return True
    except:
        return False

# ================= SSH Logic =================
def try_ssh_tunnel():
    """尝试建立 SSH 隧道，成功返回 True，失败返回 False"""
    global ssh_process, CURRENT_BASE_URL
    
    if (verbose): print(f"(>) Attempting to connect via SSH (Local:{SSH_LOCAL_PORT} -> Remote:{REMOTE_PORT})...")
    
    cmd = [
        "ssh", "-N",
        "-L", f"{SSH_LOCAL_PORT}:localhost:{REMOTE_PORT}",
        SSH_HOST
    ]
    
    try:
        ssh_process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        # 给 SSH 一点时间建立连接
        for _ in range(30):
            if ssh_process.poll() is not None:
                # 进程挂了
                _, err = ssh_process.communicate()
                print(f"(!) SSH Tunnel process died: {err.decode().strip()}")
                return False
            
            # 检查端口是否通了
            if check_api_health(SSH_LOCAL_PORT, timeout=0.5):
                if (verbose): print(f"(o) SSH Tunnel established. Using Remote Service.")
                CURRENT_BASE_URL = f"http://127.0.0.1:{SSH_LOCAL_PORT}/"
                return True
            time.sleep(0.1)
            
        print("(!) SSH Tunnel timed out (Port not reachable).")
        return False

    except Exception as e:
        print(f"(!) SSH Error: {e}")
        return False

# ================= Local Service Logic =================
def kill_port_9880():
    """
    强行杀死占用 9880 的进程。
    注意：这需要系统有 fuser 或者 lsof，WSL/Linux 通用。
    """
    if (verbose): print("(i) Cleaning up port 9880...")
    try:
        # 方法1: fuser
        subprocess.run(["fuser", "-k", "9880/tcp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass
        # 如果没有 fuser，这里可以加 lsof 的逻辑，或者依赖手动清理

def start_local_service():
    """启动本地服务"""
    global local_process, CURRENT_BASE_URL
    
    print("(>) Starting LOCAL GPT-SoVITS service...")
    
    if not os.path.exists(LOCAL_WORK_DIR):
        print(f"(!) Local directory {LOCAL_WORK_DIR} not found.")
        sys.exit(1)

    cmd = f"conda run -n {CONDA_ENV_NAME} --no-capture-output python api_v2.py"
    
    try:
        local_process = subprocess.Popen(
            cmd, cwd=LOCAL_WORK_DIR, shell=True,
            stdout=sys.stdout, stderr=sys.stderr
        )
        
        # 等待服务启动
        if (verbose): print("(...) Waiting for local service to initialize...")
        for i in range(30):
            if check_api_health(LOCAL_SERVICE_PORT, timeout=1):
                if (verbose): print(f"(o) Local service is UP on port {LOCAL_SERVICE_PORT}.")
                CURRENT_BASE_URL = f"http://127.0.0.1:{LOCAL_SERVICE_PORT}/"
                return True
            time.sleep(1)
            
        print("(!) Local service failed to start (Timeout).")
        return False
    except Exception as e:
        print(f"(!) Failed to start local subprocess: {e}")
        return False

def ensure_service_availability():
    """核心逻辑：SSH 优先 -> 失败则转本地 -> 本地不通则重启本地"""
    global CURRENT_BASE_URL
    
    # 1. 尝试 SSH
    if try_ssh_tunnel():
        return

    # 2. SSH 失败，清理 SSH 进程
    if ssh_process:
        ssh_process.terminate()

    print("(!) SSH failed. Falling back to LOCAL mode.")
    
    # 3. 检查本地服务是否已经是活的
    if check_api_health(LOCAL_SERVICE_PORT, timeout=1):
        print("(o) Existing local service detected on 9880.")
        CURRENT_BASE_URL = f"http://127.0.0.1:{LOCAL_SERVICE_PORT}/"
        return

    # 4. 本地服务不通 (或者没开)，尝试重启
    # 先清理端口，防止僵尸进程
    kill_port_9880()
    
    if start_local_service():
        return
    else:
        print("(!) Critical: Both Remote and Local services are unavailable.")
        sys.exit(1)

# ================= API Actions =================
def set_model():
    if not CURRENT_BASE_URL: return
    try:
        # 增加一点重试机制
        for _ in range(3):
            try:
                requests.get(f"{CURRENT_BASE_URL}set_gpt_weights", params={"weights_path": GPT_MODEL_PATH})
                requests.get(f"{CURRENT_BASE_URL}set_sovits_weights", params={"weights_path": SOVITS_MODEL_PATH})
                return
            except:
                time.sleep(1)
    except Exception as e:
        print(f"(!) Failed to set model weights: {e}")
        sys.exit(1)

def tts(text, output_path, lang):
    if not CURRENT_BASE_URL: return
    payload = {
        "text": text,
        "text_lang": lang,
        "ref_audio_path": REF_AUDIO_PATH,
        "prompt_text": PROMPT_TEXT,
        "prompt_lang": PROMPT_LANG,
        "top_k": 15, "top_p": 1, "temperature": 1,
        "text_split_method": "cut5", "batch_size": 1,
        "speed_factor": 1.0, "fragment_interval": 0.3,
        "seed": -1,
        "media_type": "ogg" if (output_path.endswith(".opus") or output_path.endswith(".ogg")) else "wav",
        "streaming_mode": False
    }
    try:
        resp = requests.post(f"{CURRENT_BASE_URL}tts", json=payload)
        if resp.status_code == 200:
            with open(output_path, "wb") as f:
                f.write(resp.content)
            print(f"MEDIA:{os.path.abspath(output_path)}")
        else:
            if (verbose): print(f"(!) TTS API Error: {resp.text}")
    except Exception as e:
        print(f"(!) Request Error: {e}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python tts.py <text> [output_path] [lang]")
        sys.exit(1)
    
    text = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "output.wav"
    lang = sys.argv[3] if len(sys.argv) > 3 else "zh"
    
    ensure_service_availability()
    set_model()
    tts(text, out, lang)
