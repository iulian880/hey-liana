"""Asks EchoLocal who it is, with the key from ECHO_PSK. cable/install.py uses it to see that the Echo answers.

    python cable/hello.py 127.0.0.1 6053
"""

import asyncio
import os
import sys

from aioesphomeapi import APIClient


async def hello(host: str, port: int, key: str) -> str:
    echo = APIClient(host, port, "", noise_psk=key)
    await echo.connect(login=True)
    try:
        about = await echo.device_info()
        words = await echo.get_voice_assistant_configuration(timeout=10)
    finally:
        await echo.disconnect()
    return f"{about.friendly_name}, {about.model}; se trezește la: {', '.join(sorted(w.wake_word for w in words.available_wake_words))}"


if __name__ == "__main__":
    print(asyncio.run(asyncio.wait_for(hello(sys.argv[1], int(sys.argv[2]), os.environ["ECHO_PSK"]), 30)))
