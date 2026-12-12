"""icloud-uploader [run | login | status]

run     the service (default)
login   sign in to iCloud interactively, entering the 2FA code if Apple asks
status  what has been sent so far
"""

from __future__ import annotations

import logging
import os
import sys

from .config import Config, _read
from .icloud import ICloud
from .immich import Immich
from .service import Uploader
from .store import Store


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "run"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("pyicloud", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    config = Config.from_env()
    os.makedirs(config.state_dir, mode=0o700, exist_ok=True)
    store = Store(os.path.join(config.state_dir, "uploads.db"))

    if cmd == "status":
        print(store.counts())
        return 0

    icloud = ICloud(_read(config.apple_id_file), _read(config.password_file), config.state_dir,
                    config.shared_trust_token_file)

    if cmd == "login":
        icloud.connect(ask_code=lambda: input("2FA code from your Apple device: "))
        open(os.path.join(config.state_dir, "login-done"), "w").close()
        print("Signed in; the running service resumes uploads within a few minutes.")
        return 0

    if cmd != "run":
        print(__doc__, file=sys.stderr)
        return 2
    if not config.immich_api_key:
        print("IMMICH_API_KEY (or IMMICH_API_KEY_FILE) is required", file=sys.stderr)
        return 2
    Uploader(config, Immich(config.immich_url, config.immich_api_key), icloud, store).run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
