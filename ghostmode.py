"""Command-line entry point for GhostMode."""

if __name__ == "__main__":
    try:
        from computer.cli import main
    except ModuleNotFoundError as exc:
        if exc.name not in {"cryptography", "psutil", "prompt_toolkit", "qrcode"}:
            raise
        raise SystemExit("Run python -m pip install -e . from the project folder, then ghostmode run.") from None
    raise SystemExit(main())
