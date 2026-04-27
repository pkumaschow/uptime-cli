#!/bin/bash
set -e

OS=$(uname -s)
ARCH=$(uname -m)

echo "Building uptime-cli on $OS/$ARCH"

if [ "$OS" = "Darwin" ]; then
    pyinstaller --onefile --name uptime-cli --clean --target-architecture universal2 uptime.py
else
    pyinstaller --onefile --name uptime-cli --clean uptime.py
fi
