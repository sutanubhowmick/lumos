"""Launch the Streamlit app."""

import subprocess
import sys
from pathlib import Path

SCRIPT = str(Path(__file__).with_name("app.py"))


def run():
    subprocess.run(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            SCRIPT,
            "--server.address",  # only this computer: whoever opens the page spends your money
            "localhost",
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ],
        check=False,
    )
