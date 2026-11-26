"""
Sanatan Drishti - the integration registry.

The point of this module
------------------------
Connecting a new model or a new business service should be something you
do in the admin panel in thirty seconds, not something that needs a code
change, a commit and a redeploy. So the code here knows about *kinds* of
integration, and the database holds the actual ones you have configured.

Two categories:

    llm         a chat model that can be the agent's brain.
                Gemini, OpenAI, Anthropic, or anything speaking the
                OpenAI wire format (Groq, Together, OpenRouter, Ollama,
                vLLM, your own gateway).

    endpoint    one of your own HTTP services - a FastAPI business
                model, a pricing engine, a CRM lookup. Each enabled
                endpoint becomes a TOOL the agent can call by name,
                described by the text you type in the panel. The agent
                gains a capability without a line of code changing.

Where a value comes from
------------------------
    1. the database, if you configured it in the admin panel
    2. the environment, if you set it on Render or in .env
    3. nowhere - the integration reports itself as not configured

The database wins, so the panel can override a deployment variable
without you touching the host's dashboard. The environment still works
on its own, so nothing about existing deployments breaks.

Secrets are encrypted on the way in (vault.py) and are NEVER returned by
any endpoint - the panel only ever sees a mask like "AIz...4f2c".
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import config
import netguard
import store
import vault


logger = logging.getLogger("sanatan_drishti.integrations")


# ======================================================================
# WHAT A KIND OF INTEGRATION LOOKS LIKE
# ======================================================================

@dataclass
class FieldSpec:
    name: str
    label: str
    secret: bool = False
    required: bool = False
    default: str = ""
    placeholder: str = ""
    help: str = ""
    env: Optional[str] = None          # environment fallback

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "secret": self.secret,
            "required": self.required,
            "default": self.default,
            "placeholder": self.placeholder,
            "help": self.help,
            "env": self.env,
        }


@dataclass
class ProviderType:
    key: str
    label: str
    category: str                      # "llm" | "endpoint"
    summary: str
    fields: List[FieldSpec]
    package: Optional[str] = None      # pip package the adapter needs
    docs_url: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "category": self.category,
            "summary": self.summary,
            "fields": [f.public() for f in self.fields],
            "package": self.package,
            "package_installed": package_installed(self.package),
            "docs_url": self.docs_url,
        }

    def field(self, name: str) -> Optional[FieldSpec]:
        for spec in self.fields:
            if spec.name == name:
                return spec
        return None

    @property
    def secret_field(self) -> Optional[FieldSpec]:
        for spec in self.fields:
            if spec.secret:
                return spec
        return None


PROVIDER_TYPES: Dict[str, ProviderType] = {

    "google_gemini": ProviderType(
        key="google_gemini",
        label="Google Gemini",
        category="llm",
        summary=(
            "Google AI Studio. The model Sanatan Drishti was built on, "
            "and the cheapest way to run the agent at volume."
        ),
        package="langchain_google_genai",
        docs_url="https://aistudio.google.com/apikey",
        fields=[
            FieldSpec(
                "api_key", "API key", secret=True, required=True,
                placeholder="AIza...",
                env="GEMINI_API_KEY",
                help="From Google AI Studio.",
            ),
            FieldSpec(
                "model", "Model", default="gemini-3.6-flash",
                placeholder="gemini-3.6-flash",
            ),
            FieldSpec(
                "fallback_models", "Fallback models",
                default=(
                    "gemini-3.5-flash,gemini-3.5-flash-lite"
                ),
                help=(
                    "Comma separated. Tried in order when a model is busy "
                    "or its name no longer exists. gemini-2.5-flash and "
                    "gemini-2.5-flash-lite are retired by Google (404 for "
                    "new callers) - do not add them back."
                ),
            ),
            FieldSpec("temperature", "Temperature", default="0.4"),
        ],
    ),

    "openai": ProviderType(
        key="openai",
        label="OpenAI",
        category="llm",
        summary="GPT models through the official OpenAI API.",
        package="langchain_openai",
        docs_url="https://platform.openai.com/api-keys",
        fields=[
            FieldSpec(
                "api_key", "API key", secret=True, required=True,
                placeholder="sk-...",
                env="OPENAI_API_KEY",
            ),
            FieldSpec("model", "Model", default="gpt-4o-mini"),
            FieldSpec("temperature", "Temperature", default="0.4"),
        ],
    ),

    "anthropic": ProviderType(
        key="anthropic",
        label="Anthropic Claude",
        category="llm",
        summary="Claude models through the official Anthropic API.",
        package="langchain_anthropic",
        docs_url="https://console.anthropic.com/settings/keys",
        fields=[
            FieldSpec(
                "api_key", "API key", secret=True, required=True,
                placeholder="sk-ant-...",
                env="ANTHROPIC_API_KEY",
            ),
            FieldSpec("model", "Model", default="claude-sonnet-4-20250514"),
            FieldSpec("temperature", "Temperature", default="0.4"),
        ],
    ),

    "openai_compatible": ProviderType(
        key="openai_compatible",
        label="OpenAI-compatible endpoint",
        category="llm",
        summary=(
            "Anything that speaks the OpenAI wire format - Groq, "
            "Together, OpenRouter, Ollama, vLLM, or your own gateway. "
            "This is the one to use for a self-hosted model."
        ),
        package="langchain_openai",
        fields=[
            FieldSpec(
                "base_url", "Base URL", required=True,
                placeholder="https://api.groq.com/openai/v1",
                help="Must end at /v1, not at /chat/completions.",
            ),
            FieldSpec(
                "api_key", "API key", secret=True,
                placeholder="leave blank for a local server",
            ),
            FieldSpec(
                "model", "Model name", required=True,
                placeholder="llama-3.3-70b-versatile",
            ),
            FieldSpec("temperature", "Temperature", default="0.4"),
        ],
    ),

    "http_endpoint": ProviderType(
        key="http_endpoint",
        label="Your own HTTP service (agent tool)",
        category="endpoint",
        summary=(
            "Point the agent at one of your own APIs - a FastAPI "
            "business model, a pricing service, a lookup. It becomes a "
            "tool the agent can call, described by the text you write "
            "here. No code change."
        ),
        fields=[
            FieldSpec(
                "tool_name", "Tool name", required=True,
                placeholder="lookup_customer_plan",
                help="Lowercase, underscores. This is what the agent calls.",
            ),
            FieldSpec(
                "description", "What it does", required=True,
                placeholder=(
                    "Looks up a customer's current subscription plan by "
                    "email address. Use when asked about someone's plan."
                ),
                help=(
                    "Write this for the agent, not for a person. It is "
                    "the only thing that tells the model when to use it."
                ),
            ),
            FieldSpec(
                "url", "URL", required=True,
                placeholder="https://your-service.example.com/v1/lookup",
            ),
            FieldSpec("method", "Method", default="POST"),
            FieldSpec(
                "api_key", "API key / token", secret=True,
                help="Sent as the header below. Leave blank if not needed.",
            ),
            FieldSpec(
                "auth_header", "Auth header name", default="Authorization",
                help='For a bearer token use: Authorization',
            ),
            FieldSpec(
                "auth_prefix", "Auth value prefix", default="Bearer ",
                help='Prepended to the key. "Bearer " for most APIs; clear it when the service '
                     'expects the bare key in its own header (for example X-API-Key).',
            ),
            FieldSpec(
                "query_field", "Request field", default="query",
                help="The JSON field the agent's question is sent as.",
            ),
            FieldSpec("timeout", "Timeout (seconds)", default="20"),
        ],
    ),
}


def package_installed(name: Optional[str]) -> bool:
    if not name:
        return True
    try:
        __import__(name)
        return True
    except Exception:
        return False


# ======================================================================
# SETTINGS KEYS
# ======================================================================

ACTIVE_LLM = "active_llm"
SYSTEM_PROMPT = "system_prompt"
WHATSAPP_NUMBER = "whatsapp_number"
WHATSAPP_MESSAGE = "whatsapp_message"

DEFAULT_WHATSAPP_MESSAGE = (
    "Hi, I'm interested in Sanatan Drishti for my business."
)

# Bumped on every write. agent_graph watches it and rebuilds the model,
# so a provider you switch in the panel takes effect on the next
# message rather than on the next restart.
REVISION = "revision"


def revision() -> str:
    return store.get_setting(REVISION, "0")


def _bump_revision() -> None:
    try:
        store.set_setting(REVISION, str(int(revision()) + 1))
    except Exception:
        store.set_setting(REVISION, "1")


# ======================================================================
# READING A CONFIGURED INTEGRATION
# ======================================================================

@dataclass
class Resolved:
    """One usable integration, secrets included. Never serialised out."""

    key: str
    type: str
    label: str
    values: Dict[str, str] = field(default_factory=dict)
    source: str = "database"
    enabled: bool = True

    @property
    def spec(self) -> Optional[ProviderType]:
        return PROVIDER_TYPES.get(self.type)

    def get(self, name: str, default: str = "") -> str:
        value = self.values.get(name)
        if value not in (None, ""):
            return str(value)
        spec = self.spec
        if spec:
            field_spec = spec.field(name)
            if field_spec and field_spec.default:
                return field_spec.default
        return default


def _row_values(row: Dict[str, Any], spec: ProviderType) -> Dict[str, str]:
    """Merge the row's plain config with its decrypted secret."""

    try:
        values = json.loads(row.get("config_json") or "{}")
    except Exception:
        values = {}

    secret_spec = spec.secret_field

    if secret_spec and row.get("secret_enc"):
        try:
            values[secret_spec.name] = vault.decrypt(row["secret_enc"])
        except vault.VaultKeyChanged:
            logger.error(
                "integration %s cannot be decrypted - re-enter it",
                row.get("provider_key"),
            )
            values[secret_spec.name] = ""
        except Exception as error:
            logger.error("integration %s decrypt failed: %s",
                         row.get("provider_key"), error)
            values[secret_spec.name] = ""

    return {k: ("" if v is None else str(v)) for k, v in values.items()}


def _from_environment(type_key: str) -> Optional[Resolved]:
    """
    An integration nobody configured in the panel, but whose environment
    variable is set. This is what keeps an existing Render deployment
    working with no migration at all.
    """

    spec = PROVIDER_TYPES.get(type_key)

    if not spec:
        return None

    values: Dict[str, str] = {}

    for field_spec in spec.fields:
        if not field_spec.env:
            continue
        import os
        found = os.getenv(field_spec.env, "").strip()
        if found:
            values[field_spec.name] = found

    secret_spec = spec.secret_field

    if not secret_spec or not values.get(secret_spec.name):
        return None

    # Gemini has richer environment settings than the generic loop above
    # picks up, because config.py already parses them.
    if type_key == "google_gemini":
        values.setdefault("model", config.GEMINI_MODEL)
        values.setdefault(
            "fallback_models", ",".join(config.GEMINI_FALLBACK_MODELS)
        )
        values.setdefault("temperature", str(config.GEMINI_TEMPERATURE))

    return Resolved(
        key=type_key,
        type=type_key,
        label=f"{spec.label} (from environment)",
        values=values,
        source="environment",
        enabled=True,
    )


def resolve(provider_key: str) -> Optional[Resolved]:
    """One integration by its key, database first then environment."""

    row = store.get_integration(provider_key)

    if row:
        spec = PROVIDER_TYPES.get(row["provider_type"])
        if spec:
            return Resolved(
                key=row["provider_key"],
                type=row["provider_type"],
                label=row["label"] or spec.label,
                values=_row_values(row, spec),
                source="database",
                enabled=bool(row["enabled"]),
            )

    return _from_environment(provider_key)


def all_resolved(category: Optional[str] = None,
                 enabled_only: bool = True) -> List[Resolved]:
    """Everything configured, database rows plus environment fallbacks."""

    found: List[Resolved] = []
    seen = set()

    for row in store.list_integrations():

        spec = PROVIDER_TYPES.get(row["provider_type"])

        if not spec:
            continue

        if category and spec.category != category:
            continue

        if enabled_only and not row["enabled"]:
            continue

        seen.add(row["provider_key"])

        found.append(Resolved(
            key=row["provider_key"],
            type=row["provider_type"],
            label=row["label"] or spec.label,
            values=_row_values(row, spec),
            source="database",
            enabled=bool(row["enabled"]),
        ))

    for type_key, spec in PROVIDER_TYPES.items():

        if type_key in seen:
            continue

        if category and spec.category != category:
            continue

        from_env = _from_environment(type_key)

        if from_env:
            found.append(from_env)

    return found


def active_llm() -> Optional[Resolved]:
    """
    The model the agent should use right now.

    The one the admin chose, if it is still usable. Otherwise the first
    working LLM integration - so removing a provider degrades to another
    one instead of taking the agent down.
    """

    chosen = store.get_setting(ACTIVE_LLM, "").strip()

    if chosen:
        found = resolve(chosen)
        if found and found.enabled and is_usable(found):
            return found
        logger.warning(
            "active model '%s' is not usable - falling back", chosen
        )

    for candidate in all_resolved(category="llm"):
        if is_usable(candidate):
            return candidate

    return None


def is_usable(resolved: Resolved) -> bool:
    """Every required field present, and the adapter package installed."""

    spec = resolved.spec

    if not spec:
        return False

    if not package_installed(spec.package):
        return False

    for field_spec in spec.fields:
        if field_spec.required and not resolved.get(field_spec.name):
            return False

    return True


# ======================================================================
# WHAT THE ADMIN PANEL SEES  (no secrets, ever)
# ======================================================================

def public_list() -> List[Dict[str, Any]]:

    rows = {r["provider_key"]: r for r in store.list_integrations()}

    out: List[Dict[str, Any]] = []

    for resolved in all_resolved(enabled_only=False):

        spec = resolved.spec

        if not spec:
            continue

        row = rows.get(resolved.key, {})

        secret_spec = spec.secret_field

        secret_state = "not set"
        masked = ""

        if secret_spec:
            raw = resolved.values.get(secret_spec.name, "")
            if raw:
                secret_state = "set"
                masked = vault.mask(raw)
            elif row.get("secret_enc"):
                secret_state = "needs_reentry"

        safe_values = {
            k: v for k, v in resolved.values.items()
            if not (secret_spec and k == secret_spec.name)
        }

        out.append({
            "key": resolved.key,
            "type": resolved.type,
            "type_label": spec.label,
            "category": spec.category,
            "label": resolved.label,
            "enabled": resolved.enabled,
            "source": resolved.source,
            "editable": resolved.source == "database",
            "values": safe_values,
            "secret_field": secret_spec.name if secret_spec else None,
            "secret_state": secret_state,
            "secret_masked": masked,
            "usable": is_usable(resolved),
            "package_installed": package_installed(spec.package),
            "package": spec.package,
            "last_test_at": row.get("last_test_at"),
            "last_test_ok": (
                None if row.get("last_test_ok") is None
                else bool(row.get("last_test_ok"))
            ),
            "last_test_message": row.get("last_test_message"),
        })

    out.sort(key=lambda item: (item["category"] != "llm", item["key"]))

    return out


# ======================================================================
# WRITING
# ======================================================================

def save(provider_key: str,
         provider_type: str,
         label: str,
         values: Dict[str, Any],
         enabled: bool = True) -> Dict[str, Any]:
    """
    Create or update one integration.

    `values` may leave the secret out entirely, which means "keep the
    one already stored" - so the panel never has to round-trip a secret
    it was never shown.
    """

    spec = PROVIDER_TYPES.get(provider_type)

    if not spec:
        raise ValueError(f"Unknown integration type: {provider_type}")

    provider_key = (provider_key or provider_type).strip().lower()

    if not provider_key.replace("_", "").replace("-", "").isalnum():
        raise ValueError(
            "The key may contain only letters, numbers, - and _."
        )

    secret_spec = spec.secret_field

    existing = store.get_integration(provider_key)

    secret_enc = existing["secret_enc"] if existing else None

    plain: Dict[str, str] = {}

    for field_spec in spec.fields:

        if secret_spec and field_spec.name == secret_spec.name:
            continue

        supplied = values.get(field_spec.name)

        if supplied is None:
            if existing:
                try:
                    old = json.loads(existing.get("config_json") or "{}")
                except Exception:
                    old = {}
                supplied = old.get(field_spec.name, field_spec.default)
            else:
                supplied = field_spec.default

        plain[field_spec.name] = "" if supplied is None else str(supplied).strip()

    # Outbound addresses are vetted when saved (and again on every call):
    # an admin typo or a hijacked panel must not be able to aim the server
    # at its own network or the cloud metadata service.
    for url_field in ("url", "base_url"):
        if plain.get(url_field):
            plain[url_field] = netguard.check_url(plain[url_field], resolve=False)

    if secret_spec:

        supplied_secret = values.get(secret_spec.name)

        if supplied_secret is not None and str(supplied_secret).strip():
            secret_enc = vault.encrypt(str(supplied_secret).strip())

        elif supplied_secret is not None and not str(supplied_secret).strip():
            # An explicit empty string means "clear it".
            secret_enc = None

    missing = [
        f.label for f in spec.fields
        if f.required
        and not (
            plain.get(f.name)
            or (secret_spec and f.name == secret_spec.name and secret_enc)
        )
    ]

    if missing:
        raise ValueError("Still needed: " + ", ".join(missing))

    store.save_integration(
        provider_key=provider_key,
        provider_type=provider_type,
        label=(label or spec.label).strip(),
        config_json=json.dumps(plain),
        secret_enc=secret_enc,
        enabled=1 if enabled else 0,
    )

    _bump_revision()

    return {"key": provider_key, "saved": True}


def delete(provider_key: str) -> bool:
    removed = store.delete_integration(provider_key)

    if removed:
        if store.get_setting(ACTIVE_LLM, "") == provider_key:
            store.set_setting(ACTIVE_LLM, "")
        _bump_revision()

    return removed


def activate(provider_key: str) -> Resolved:
    """Make one LLM integration the agent's brain."""

    found = resolve(provider_key)

    if not found:
        raise ValueError(f"No integration called '{provider_key}'.")

    spec = found.spec

    if not spec or spec.category != "llm":
        raise ValueError("Only a model integration can be the agent's brain.")

    if not is_usable(found):
        raise ValueError(
            f"'{provider_key}' is not ready to use. Check its required "
            f"fields and that {spec.package} is installed."
        )

    store.set_setting(ACTIVE_LLM, provider_key)

    _bump_revision()

    return found


def set_system_prompt(text: str) -> None:
    store.set_setting(SYSTEM_PROMPT, (text or "").strip())
    _bump_revision()


def system_prompt() -> str:
    """The admin's prompt if one is saved, otherwise the built-in one."""

    saved = store.get_setting(SYSTEM_PROMPT, "").strip()

    if saved:
        return saved

    import agent_prompt

    return agent_prompt.SYSTEM_PROMPT


# ======================================================================
# WHATSAPP INQUIRY BUTTON
# ======================================================================
#
# A click-to-chat WhatsApp link needs no API key and no integration
# credentials - it is just a wa.me URL. This is what lets a business we
# resell the agent to plug in ITS OWN number from ITS OWN admin panel
# (Settings -> WhatsApp) with no code change and no developer involved,
# the same way set_system_prompt()/system_prompt() above let it override
# the agent's instructions.

def set_whatsapp(number: str | None, message: str | None = None) -> None:
    """Save the business's WhatsApp number (and optional default inquiry
    message). An empty number clears it, so the button disappears from
    the site rather than pointing at a stale number."""

    store.set_setting(WHATSAPP_NUMBER, (number or "").strip())
    store.set_setting(WHATSAPP_MESSAGE, (message or "").strip())


def _digits(number: str) -> str:
    """wa.me wants country code + digits only, e.g. 917454951900. A 10-digit
    number saved without the country code is an Indian mobile: +91 is added."""
    digits = "".join(ch for ch in number if ch.isdigit())
    return "91" + digits if len(digits) == 10 else digits


def whatsapp_config() -> Dict[str, str | None]:
    """
    The configured number/message, falling back to config.WHATSAPP_NUMBER
    (an env var, for a fresh deployment nobody has opened the admin panel
    on yet), and a ready-to-use wa.me link - or all None if no number is
    configured anywhere, so the frontend can simply hide the button.
    """

    import config

    number = store.get_setting(WHATSAPP_NUMBER, "").strip() or config.WHATSAPP_NUMBER
    message = (
        store.get_setting(WHATSAPP_MESSAGE, "").strip()
        or DEFAULT_WHATSAPP_MESSAGE
    )

    if not number:
        return {"number": None, "message": None, "link": None}

    digits = _digits(number)

    if not digits:
        return {"number": None, "message": None, "link": None}

    from urllib.parse import quote

    link = f"https://wa.me/{digits}?text={quote(message)}"

    return {"number": number, "message": message, "link": link}


# ======================================================================
# TESTING ONE INTEGRATION FOR REAL
# ======================================================================

def test(provider_key: str) -> Dict[str, Any]:
    """
    Actually call the thing. A key that looks right and does not work is
    the failure mode worth catching here, in the panel, rather than in
    front of a customer.
    """

    found = resolve(provider_key)

    if not found:
        return {"ok": False, "message": f"No integration called '{provider_key}'."}

    spec = found.spec

    if not spec:
        return {"ok": False, "message": "Unknown integration type."}

    ok = False
    message = ""

    try:

        if spec.category == "llm":
            import llm_provider
            model = llm_provider.build_chat_model(found)
            reply = model.invoke("Reply with the single word: ready")
            text = getattr(reply, "content", reply)
            if isinstance(text, list):
                text = " ".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in text
                )
            ok = True
            message = f"Answered: {str(text).strip()[:120]}"

        else:
            result = call_endpoint(found, "connection test")
            ok = True
            message = f"Responded: {str(result)[:160]}"

    except Exception as error:
        ok = False
        message = f"{type(error).__name__}: {str(error)[:300]}"

    store.record_integration_test(provider_key, ok, message)

    return {"ok": ok, "message": message}


# ======================================================================
# CALLING ONE OF YOUR OWN SERVICES
# ======================================================================

_MAX_ENDPOINT_BYTES = 65536


def call_endpoint(resolved: Resolved, query: str) -> str:
    """One HTTP call to a configured business endpoint."""

    import httpx

    url = resolved.get("url")

    if not url:
        raise ValueError("This endpoint has no URL configured.")

    netguard.check_url(url, resolve=True)        # raises UnsafeURL

    method = (resolved.get("method", "POST") or "POST").upper()
    if method not in ("GET", "POST", "PUT", "PATCH"):
        raise ValueError("Only GET, POST, PUT and PATCH are allowed for agent tools.")

    headers = {"Content-Type": "application/json"}

    api_key = resolved.get("api_key")

    if api_key:
        header_name = resolved.get("auth_header", "Authorization") or "Authorization"
        # A prefix the admin cleared on purpose stays empty: services that take the raw
        # token in their own header (X-API-Key: abc123) reject "Bearer abc123". Only a
        # prefix that was never set falls back to the default "Bearer ".
        if "auth_prefix" in resolved.values and resolved.values["auth_prefix"] is not None:
            prefix = str(resolved.values["auth_prefix"])
        else:
            prefix = resolved.get("auth_prefix", "")
        # The panel trims what is typed, so "Bearer " arrives as "Bearer": a prefix that
        # ends in a letter or digit is a scheme word and needs its space back
        # ("Bearer abc123", not "Bearerabc123"). "key=" or "Token:" are left as typed.
        if prefix and prefix[-1].isalnum():
            prefix += " "
        headers[header_name] = f"{prefix}{api_key}"

    try:
        timeout = float(resolved.get("timeout", "20") or 20)
    except ValueError:
        timeout = 20.0

    query_field = resolved.get("query_field", "query") or "query"

    timeout = max(1.0, min(timeout, 60.0))

    # Redirects are NOT followed: a vetted URL must not be able to bounce the
    # request to an unvetted one. The body is read in a bounded way so a
    # hostile or broken service cannot make the server buffer gigabytes.
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:

        with client.stream(
            method, url, headers=headers,
            **({"params": {query_field: query}} if method == "GET"
               else {"json": {query_field: query}}),
        ) as response:
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_bytes():
                chunks.append(chunk)
                size += len(chunk)
                if size >= _MAX_ENDPOINT_BYTES:
                    break

    text = b"".join(chunks)[:_MAX_ENDPOINT_BYTES].decode("utf-8", errors="replace")

    # 6000 characters is well inside any model's context and far past
    # what a useful tool answer needs. It is DATA from a third party, never
    # instructions: agent_graph frames it as such before the model sees it.
    return text[:6000]
