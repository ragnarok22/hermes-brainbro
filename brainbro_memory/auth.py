"""Authorize or disconnect a single profile from the trusted agent host."""

import argparse
import time
import webbrowser
from getpass import getpass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .client import BrainBroError, error_message
from .config import Settings, SettingsError
from .oauth import OAuthSession


def login(home, settings, *, manual=False):
    callbacks = []

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(5)
            super().setup()

        def log_message(self, format, *args):
            # The request target contains the authorization code.
            pass

        def do_GET(self):
            if self.headers.get("Host") != host or not self.path.startswith("/callback?"):
                self.send_error(404)
                return
            callbacks.append(f"http://{host}{self.path}")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Return to Hermes to check the connection. You may close this tab.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        host = f"127.0.0.1:{server.server_port}"

        def authorize(url):
            print("Choose Read and restrict access to the intended collections in BrainBro.")
            if manual:
                print(
                    "Open this address on your computer and copy the final localhost URL:\n" + url
                )
                return getpass("Redirect URL (hidden): ").strip()
            if not webbrowser.open(url):
                print("Open this address in your browser:\n" + url)
            deadline = time.monotonic() + 300
            while not callbacks:
                server.timeout = deadline - time.monotonic()
                if server.timeout <= 0:
                    raise SettingsError("BrainBro sign-in timed out.")
                server.handle_request()
            return callbacks[0]

        OAuthSession.login(home, settings, f"http://{host}/callback", authorize)


def main():
    from .profile import _profile_env, active_profile_home

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("login", "logout"))
    parser.add_argument("--home", type=Path, help="Hermes profile directory")
    parser.add_argument("--manual", action="store_true", help="Paste the browser redirect over SSH")
    args = parser.parse_args()
    try:
        home = args.home.resolve(strict=True) if args.home else active_profile_home()
        settings = Settings.from_reader(_profile_env(home).get)
        if settings.auth != "oauth":
            raise SettingsError(
                "Save BRAINBRO_AUTH=oauth and the MCP endpoint in the profile first."
            )
        if args.action == "login":
            login(home, settings, manual=args.manual)
            print("BrainBro connected. Open a new Hermes conversation and run brainbro_status.")
        else:
            OAuthSession.current(home, settings.url).logout(settings.timeout)
            print("BrainBro connection revoked and local tokens removed.")
    except BrainBroError as error:
        parser.exit(1, error_message(error.code) + "\n")
    except SettingsError as error:
        parser.exit(1, str(error) + "\n")
    except (OSError, ValueError, EOFError, KeyboardInterrupt):
        parser.exit(1, "BrainBro authorization stopped. Check the profile and connection.\n")


if __name__ == "__main__":
    main()
