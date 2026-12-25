"""Settings for the local MQTT broker (amqtt), which runs from its own environment in `.tools/mqtt`.

amqtt pins a websockets version older than the one the applications use, so it is kept out of the project's
environment; the applications only need an MQTT client (paho-mqtt). The broker listens on 127.0.0.1, needs a
user name and password from everyone, and lets each device publish only under its own topic:

| User | Password | Publish | Subscribe |
|---|---|---|---|
| `device-<factory>-<code>` | the device's credential (`services.device_token`) | `garmentos/<factory>/devices/<code>/#` | nothing |
| `factorytrack-ingest` | `mqtt.ingest_password` | nothing | `garmentos/+/devices/+/+` |

Passwords are stored as Argon2 hashes, made by the broker environment's own hasher.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable
from pathlib import Path

from .mqtt import INGEST_USER, TOPICS, ingest_password
from .services import device_token

ROOT = Path(__file__).resolve().parents[4]
TOOLS = ROOT / ".tools/mqtt/bin"
HASH = "import json, sys\nfrom pwdlib import PasswordHash\nh = PasswordHash.recommended()\n" + (
    "for user, pw in json.load(sys.stdin).items():\n    print(f'{user}:{h.hash(pw)}')\n"
)


def available() -> bool:
    return (TOOLS / "amqtt").exists()


def device_user(factory_id: int, code: str) -> str:
    return f"device-{factory_id}-{code}"


def users(secret: str, devices: Iterable[tuple[int, str]]) -> dict[str, tuple[str, list[str], list[str]]]:
    """User name -> (password, topics it may publish to, topics it may subscribe to)."""
    out: dict[str, tuple[str, list[str], list[str]]] = {INGEST_USER: (ingest_password(secret), [], [TOPICS])}
    for factory_id, code in devices:
        out[device_user(factory_id, code)] = (
            device_token(secret, factory_id, code),
            [f"garmentos/{factory_id}/devices/{code}/#"],
            [],
        )
    return out


def prepare(folder: Path, port: int, accounts: dict[str, tuple[str, list[str], list[str]]]) -> Path:
    """Write the password file and the broker settings into `folder`; returns the settings file."""
    if not available():
        raise RuntimeError("The MQTT broker is not installed. Run `make mqtt-setup`.")
    folder.mkdir(parents=True, exist_ok=True)
    hashed = subprocess.run(
        [str(TOOLS / "python"), "-I", "-c", HASH],
        input=json.dumps({u: pw for u, (pw, _, _) in accounts.items()}),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    passwords = folder / "passwd"
    passwords.write_text(hashed)
    passwords.chmod(0o600)
    settings = {  # JSON is valid YAML
        "listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{port}"}},
        "plugins": {
            "amqtt.plugins.authentication.FileAuthPlugin": {"password_file": str(passwords)},
            "amqtt.plugins.topic_checking.TopicAccessControlListPlugin": {
                "publish_acl": {u: pub for u, (_, pub, _) in accounts.items()},
                "acl": {u: sub for u, (_, _, sub) in accounts.items()},  # what each user may subscribe to
            },
        },
    }
    config = folder / "broker.yaml"
    config.write_text(json.dumps(settings, indent=2))
    return config


def command(config: Path) -> list[str]:
    return [str(TOOLS / "amqtt"), "-c", str(config)]
