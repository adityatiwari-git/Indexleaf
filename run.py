"""Start Indexleaf locally, or pass a Django management command, e.g. python run.py test."""
import os
import sys
import webbrowser
from threading import Timer


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings")
    try:
        from django.core.management import execute_from_command_line
    except ModuleNotFoundError:
        raise SystemExit("Run python -m pip install -r requirements.txt first.")

    if len(sys.argv) > 1:
        execute_from_command_line(sys.argv)
        return

    from django import setup
    from django.core.management import call_command

    setup()
    call_command("migrate", interactive=False, verbosity=0)
    url = "http://127.0.0.1:8660/"
    print(f"Open {url} in your browser. Press Ctrl+C here to stop.", flush=True)
    if not os.getenv("INDEXLEAF_NO_BROWSER"):
        Timer(1, webbrowser.open, args=[url]).start()
    call_command("runserver", "127.0.0.1:8660", use_reloader=False)


if __name__ == "__main__":
    main()
