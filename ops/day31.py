"""Read-only checks for a Day 31 recording. Run from the repository root."""
import argparse
import hashlib
import subprocess
from pathlib import Path
from urllib.request import urlopen

from check import check_server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vps", help="SSH destination, e.g. deploy@host")
    parser.add_argument("--key", type=Path, default=Path.home()/".ssh"/"f1_insight_deploy")
    args = parser.parse_args()
    origin = "https://f1insight.mooo.com"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    print("Local HEAD:", revision)
    check_server(origin, revision)
    url = origin + "/download/f1-insight.apk"
    with urlopen(url, timeout=25) as response:
        if response.url != url or response.headers.get_content_type() != "application/vnd.android.package-archive":
            raise SystemExit("Unexpected APK response")
        digest = hashlib.file_digest(response, "sha256").hexdigest()
        print("APK:", response.status, url)
        print("SHA-256:", digest)
    if not args.vps:
        return
    script = Path(__file__).with_suffix(".sh").read_text(encoding="utf-8").encode()
    result = subprocess.run(
        ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
         "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10", "-i", str(args.key),
         "--", args.vps, "sh -s"], input=script, stdout=subprocess.PIPE,
    )
    output = result.stdout.decode()
    print(output, end="")
    if result.returncode or f"API: {revision}" not in output.splitlines() or \
            f"{digest}  ../downloads/f1-insight.apk" not in output.splitlines():
        raise SystemExit("VPS check failed: verify SSH, deployment and APK")
    print("OK: HEAD = public API = VPS API; public APK = VPS APK")


if __name__ == "__main__":
    main()
