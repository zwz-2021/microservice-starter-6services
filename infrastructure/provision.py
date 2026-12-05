"""Prepare isolated local Compose credentials and the verified OTel agent."""
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
CONFIG = LOCAL / "observability-compose"
VERSION = "2.33.1"
AGENT_NAME = f"opentelemetry-javaagent-{VERSION}.jar"
AGENT_SHA256 = "e43a270df53c6f423e0ab157be9c27ccc01d5dc3232e162fe54777573db2f149"
AGENT_URL = (
    "https://repo.maven.apache.org/maven2/io/opentelemetry/javaagent/"
    f"opentelemetry-javaagent/{VERSION}/{AGENT_NAME}"
)


def verify(path):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != AGENT_SHA256:
        raise ValueError(f"Unexpected SHA-256 for {path}.")


def prepare_agent():
    dest = LOCAL / "observability-tools" / AGENT_NAME
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        verify(dest)
        return
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        download = Path(temp) / AGENT_NAME
        with urlopen(AGENT_URL, timeout=120) as source, download.open("wb") as out:
            shutil.copyfileobj(source, out)
        verify(download)
        download.replace(dest)


def prepare_credentials():
    if CONFIG.exists():
        if not all((CONFIG / name).is_file() for name in ("private.pem", "public.pem", "config.env")):
            raise RuntimeError(f"Incomplete configuration in {CONFIG}. Check the existing files.")
        print(f"Using existing credentials in {CONFIG}")
        return

    # Publish the set together, without overwriting an existing installation.
    with tempfile.TemporaryDirectory(dir=LOCAL) as temp:
        stage = Path(temp) / "credentials"
        stage.mkdir(mode=0o700)
        private = stage / "private.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt",
                        "rsa_keygen_bits:2048", "-out", str(private)], check=True)
        subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout",
                        "-out", str(stage / "public.pem")], check=True)

        names = ["OBS_MYSQL_ROOT_PASSWORD", "ORDER_SERVICE_TOKEN", "CART_SERVICE_TOKEN",
                 "INVENTORY_SERVICE_TOKEN", "ADMIN_PASSWORD"]
        for service in ("user", "product", "inventory", "cart", "order", "payment"):
            names.extend(f"{service.upper()}_{suffix}" for suffix in ("DB_PASSWORD", "MIGRATION_PASSWORD"))
        config = "".join(f"{name}={secrets.token_hex(32)}\n" for name in names)
        (stage / "config.env").write_text(config + "ADMIN_USERNAME=compose_admin\n", encoding="ascii")
        os.chmod(stage / "config.env", 0o600)
        # Compose file-backed secrets are bind mounts on Linux. The host directory
        # (0700) protects keys; inside the container the unprivileged JVM must read them.
        os.chmod(private, 0o444)
        os.chmod(stage / "public.pem", 0o444)
        stage.rename(CONFIG)
    print(f"Prepared local Compose credentials in {CONFIG}")


if __name__ == "__main__":
    prepare_agent()
    prepare_credentials()
