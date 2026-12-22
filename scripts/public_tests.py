"""Start the service on a free port, run tests/public (or the arguments given) against it, then stop it."""
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]

url = f"http://127.0.0.1:{port}"
env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "BASE_URL": url, "LOG_LEVEL": "WARNING"}
service = subprocess.Popen([sys.executable, "-m", "app"], env=env)
try:
    for _ in range(100):
        if service.poll() is not None:
            sys.exit("The service did not start; its error is above.")
        try:
            urllib.request.urlopen(url)
        except urllib.error.HTTPError:
            break  # any HTTP answer means it is up
        except OSError:
            time.sleep(0.2)
    else:
        sys.exit("The service did not answer within 20 seconds.")
    code = subprocess.call([sys.executable, "-m", "pytest", "-q", *(sys.argv[1:] or ["tests/public"])], env=env)
finally:
    service.terminate()
    service.wait(timeout=15)
sys.exit(code)
