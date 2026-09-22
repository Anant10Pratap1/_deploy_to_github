"""
Sanatan Drishti - launcher.

Use this instead of `uvicorn api:app --reload` when something will not
open. It imports the application one piece at a time and prints the
exact failure in plain language, instead of a wall of traceback or - far
worse - a reloader that stays alive while serving nothing.

    python start.py
    python start.py --port 8080
    python start.py --host 0.0.0.0        (reachable from your phone/LAN)

If every check passes it starts the server and prints the links.
"""

from __future__ import annotations

import argparse
import socket
import sys
import traceback


LINE = "=" * 68


def fail(title: str, detail: str, fix: str) -> None:
    print()
    print(LINE)
    print(f"  COULD NOT START: {title}")
    print(LINE)
    print()
    print(f"  {detail}")
    print()
    print("  How to fix it:")
    for step in fix.strip().splitlines():
        print(f"    {step.strip()}")
    print()
    sys.exit(1)


def step(label: str, fn):
    print(f"  checking {label:<34}", end="", flush=True)
    try:
        result = fn()
    except Exception as error:
        print("FAILED")
        return error
    print("ok")
    return result


def local_ip() -> str:
    """The address other devices on your wifi can use."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1" if host == "0.0.0.0" else host, port))
            return True
        except OSError:
            return False


def main() -> None:

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-reload", action="store_true")
    args = parser.parse_args()

    print()
    print(LINE)
    print("  SANATAN DRISHTI - starting")
    print(LINE)
    print(f"  python {sys.version.split()[0]}")
    print()

    # ------------------------------------------------------------------
    # 1. Third-party packages
    # ------------------------------------------------------------------

    def packages():
        missing = []
        for module, pip_name in [
            ("fastapi", "fastapi"),
            ("uvicorn", "uvicorn[standard]"),
            ("pydantic", "pydantic"),
            ("dotenv", "python-dotenv"),
            ("astropy", "astropy"),
            ("numpy", "numpy"),
            ("geopy", "geopy"),
            ("timezonefinder", "timezonefinder"),
            ("langchain_core", "langchain-core"),
            ("langgraph", "langgraph"),
            ("cryptography", "cryptography"),
            ("httpx", "httpx"),
        ]:
            try:
                __import__(module)
            except Exception:
                missing.append(pip_name)
        if missing:
            raise ImportError(", ".join(missing))
        return True

    def model_adapters():
        """
        At least one provider adapter has to be present, but WHICH one
        is the operator's choice - the agent runs on any of them. So
        this is a separate check that names them all rather than a hard
        requirement on Gemini.
        """
        found = []
        for module, pip_name in [
            ("langchain_google_genai", "langchain-google-genai"),
            ("langchain_openai", "langchain-openai"),
            ("langchain_anthropic", "langchain-anthropic"),
        ]:
            try:
                __import__(module)
                found.append(pip_name)
            except Exception:
                pass
        if not found:
            raise ImportError(
                "no model adapter installed (langchain-google-genai, "
                "langchain-openai or langchain-anthropic)"
            )
        return found

    result = step("installed packages", packages)

    if isinstance(result, Exception):
        fail(
            "packages are missing",
            f"Python cannot import: {result}",
            """
            pip install -r requirements.txt
            (if you use a virtual environment, activate it first)
            """,
        )

    # ------------------------------------------------------------------
    # 2. Our own modules, one at a time
    # ------------------------------------------------------------------

    result = step("model adapters", model_adapters)

    if isinstance(result, Exception):
        fail(
            "no model provider adapter is installed",
            f"{result}",
            """
            pip install -r requirements.txt

            The agent can run on Gemini, OpenAI or Claude, but at least
            one adapter package has to be installed.
            """,
        )

    for name in [
        "config", "runtime", "plans", "store", "vault", "angles", "kundli",
        "astro", "astro_service", "report_builder", "deps",
        "agent_prompt", "integrations",
    ]:
        result = step(f"module {name}.py", lambda name=name: __import__(name))

        if isinstance(result, Exception):
            print()
            print(LINE)
            print(f"  {name}.py failed to import")
            print(LINE)
            print()
            traceback.print_exception(
                type(result), result, result.__traceback__
            )
            print()
            print("  Send the lines above to Claude - that is the error.")
            print()
            sys.exit(1)

    # ------------------------------------------------------------------
    # 3. The application itself
    # ------------------------------------------------------------------

    result = step("the web application", lambda: __import__("api"))

    if isinstance(result, Exception):
        print()
        traceback.print_exception(type(result), result, result.__traceback__)
        print()
        print("  Send the lines above to Claude - that is the error.")
        print()
        sys.exit(1)

    import api
    import config

    # ------------------------------------------------------------------
    # 4. Files and port
    # ------------------------------------------------------------------

    def pages():
        missing = [
            f"{page}.html"
            for page in api.PAGES
            if not (api.WEB_DIR / f"{page}.html").is_file()
        ]
        if missing:
            raise FileNotFoundError(", ".join(missing))
        return True

    result = step("website files", pages)

    if isinstance(result, Exception):
        fail(
            "the website files are missing",
            f"Not found in {api.WEB_DIR}: {result}",
            """
            The web folder must sit next to api.py and contain
            index.html, demo.html, contact.html, sample.html,
            admin.html, app.css and app.js.
            """,
        )

    if not port_is_free(args.host, args.port):
        fail(
            f"port {args.port} is already in use",
            "Something is already listening there - most likely an older "
            "copy of this server still running in another window.",
            f"""
            Close the other terminal window, or start on another port:
              python start.py --port {args.port + 1}

            To find what is using it on Windows:
              netstat -ano | findstr :{args.port}
            """,
        )

    # ------------------------------------------------------------------
    # 5. Ready
    # ------------------------------------------------------------------

    shown = "127.0.0.1" if args.host in ("127.0.0.1", "localhost") else local_ip()

    print()
    print(LINE)
    print("  READY")
    print(LINE)
    print()
    base = f"http://{shown}:{args.port}"

    print(f"  OPEN THIS        {base}/demo")
    print("                   the live agent demo - chat, chart, kundli,")
    print("                   dasha and the full reading, side by side")
    print()
    print(f"  Home             {base}/")
    print(f"  Request a demo   {base}/contact")
    print(f"  Sample           {base}/sample")
    print(f"  Business / API   {base}/business")
    print()
    print(f"  CONTROL PANEL    {base}/admin")
    print("                   add API keys, switch model provider,")
    print("                   connect your services, read enquiries")
    print()
    print(f"  API explorer     {base}/docs")
    print(f"  Health           {base}/api/health")
    print()

    if args.host == "0.0.0.0":
        print(f"  On your wifi     http://{local_ip()}:{args.port}")
        print("                   (phone, tablet, another laptop)")
        print()

    try:
        import agent_graph
        agent = agent_graph.describe()
    except Exception:
        agent = {"ready": False}

    if agent.get("ready"):
        print(f"  Agent runs on    {agent.get('model')} "
              f"({agent.get('provider_label') or agent.get('provider')})")
        tools = agent.get("tools") or []
        print(f"  Agent tools      {', '.join(tools) or 'none'}")
        print()
    else:
        print("  ! No model provider is configured, so the agent and the")
        print("    written reading return 503. The chart, kundli and dasha")
        print("    still work - they need no model at all.")
        print("    Fix it either way:")
        print("      - put GEMINI_API_KEY=... in .env and restart, or")
        print(f"      - open {base}/admin and add a provider there")
        print()

    if not config.ADMIN_TOKEN:
        print("  ! ADMIN_TOKEN is not set, so the admin panel stays closed.")
        print("    Add ADMIN_TOKEN=something-long to .env to open it.")
        print()

    print("  Press CTRL+C to stop.")
    print(LINE)
    print()

    import uvicorn

    uvicorn.run(
        "api:app",
        host=args.host,
        port=args.port,
        reload=not args.no_reload,
    )


if __name__ == "__main__":
    main()
