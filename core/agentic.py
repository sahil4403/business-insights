import hashlib
import json
from datetime import date

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.cache import patch_vary_headers
from django.views.decorators.csrf import csrf_exempt
from django.views.defaults import page_not_found as default_page_not_found

from core.public_site import (
    ADDRESS_COUNTRY,
    ADDRESS_REGION,
    MCP_PROTOCOL_VERSION,
    MCP_SERVER_CARD_NAME,
    MCP_SERVER_NAME,
    MCP_SERVER_VERSION,
    MCP_SUPPORTED_VERSIONS,
    PRODUCT_NAME,
    SITE_DESCRIPTION,
    SITE_KEYWORDS,
    SITE_NAME,
    base_url,
    contact_email,
    github_org_url,
    github_url,
)

MCP_TOOLS = [
    {
        "name": "get_site_overview",
        "title": "Get site overview",
        "description": (
            "Return a public overview of Business Insights, the construction "
            "business management system for Shri Raj Construction."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "list_public_resources",
        "title": "List public resources",
        "description": (
            "List the public documentation, discovery files, and trust pages "
            "available on this site."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "get_contact_details",
        "title": "Get contact details",
        "description": (
            "Return the public contact and support details for Shri Raj "
            "Construction and Business Insights."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    },
]


def _home_markdown():
    base = base_url()
    return f"""# {PRODUCT_NAME} — {SITE_NAME}

> {SITE_DESCRIPTION}

## What Business Insights does

- Tracks trips for tractors, Hyva trucks, and JCB machines, including driver and vehicle records.
- Maintains customer ledgers with opening balances, trip charges, payments, and outstanding statements.
- Records expenses, payment reports, and vehicle document expiry alerts.
- Manages labour wages (rozi), advances, holidays, attendance, and settlement statements.
- Gives owners and office staff a shared view of revenue, outstanding balances, and profitability.

## When to use this site

Use this site when you need to:

- Understand what Business Insights is and which business processes it covers.
- Discover public documentation, machine-readable metadata, or the MCP server.
- Find contact and trust information for Shri Raj Construction.

Do not use public endpoints to look for customer, payment, or labour records. Those records require an authorised account.

## Public resources

- [Documentation]({base}/docs/): public API and developer documentation.
- [MCP server]({base}/mcp): Streamable HTTP Model Context Protocol endpoint.
- [MCP Server Card]({base}/mcp/server-card): machine-readable server metadata.
- [AI Catalog]({base}/.well-known/ai-catalog.json): domain-level discovery for AI agents.
- [Sitemap]({base}/sitemap.xml): list of public pages.
- [llms.txt]({base}/llms.txt): this agent guidance file.
- [About]({base}/about/), [Contact]({base}/contact/), [Privacy]({base}/privacy/).

## Access

The application at [{base}/login/]({base}/login/) requires an account issued by the administrator. Public endpoints expose only product information and read-only discovery data.
"""


def _about_markdown():
    base = base_url()
    return f"""# About Shri Raj Construction and Business Insights

Shri Raj Construction & Building Materials Supplier is a construction and building-materials supply business operating in the Vidarbha region of Maharashtra, India. The business supplies sand, gravel, cement, and other building materials, and operates tractors, Hyva trucks, and JCB machines for delivery and site work.

{PRODUCT_NAME} is the internal software system that runs the day-to-day record keeping for the business. It replaces scattered notebooks and spreadsheets with one shared source of truth for trips, payments, expenses, vehicles, customers, and labour.

## What the system manages

- Trips, drivers, vehicles, and JCB hours.
- Customer ledgers, payments, and outstanding balances.
- Expenses, payment reports, and vehicle document expiry alerts.
- Labour wages, rozi, advances, holidays, and settlements.

## Who uses it

Owners, office staff, and site operators use {PRODUCT_NAME}. Access is role-based: administrators manage the full business, while operators see only their own work. The system is a production internal tool, not a public marketplace or consumer app.

## Technology

{PRODUCT_NAME} is a Django web application with a server-rendered interface and a mobile-friendly layout. Public documentation, an MCP server, and machine-readable discovery files are available for AI agents and developers.

## Links

- [Documentation]({base}/docs/)
- [Contact]({base}/contact/)
- [Privacy]({base}/privacy/)
- [GitHub repository]({github_url()})
"""


def _contact_markdown():
    base = base_url()
    return f"""# Contact Shri Raj Construction

For questions about {PRODUCT_NAME}, data access, account setup, or this website, use the channels below.

## Support and technical contact

- Email: {contact_email()}
- GitHub issues: {github_url()}/issues

## Business location

Shri Raj Construction & Building Materials Supplier
Vidarbha, Maharashtra, India

## Accounts and access

{PRODUCT_NAME} is an internal system. Accounts are created by the administrator. If you need access, contact the administrator with your name, role, and the work you need to perform. Do not share passwords or session links.

## Security reports

If you believe you found a security issue, contact us privately by email before publishing details. Include the URL, a description, and steps to reproduce.

## Links

- [About]({base}/about/)
- [Documentation]({base}/docs/)
- [Privacy]({base}/privacy/)
"""


def _privacy_markdown():
    base = base_url()
    return f"""# Privacy Policy

{PRODUCT_NAME} is an internal business management system for Shri Raj Construction & Building Materials Supplier. This policy explains what data the system stores and how it is handled.

## Data we store

The system stores business records such as trips, vehicles, customers, payments, expenses, labour attendance and wages, ledger entries, and the names and contact details of customers, drivers, and labourers. These records are used only to run the business.

## Cookies and local storage

{PRODUCT_NAME} uses a session cookie to keep signed-in users logged in, a CSRF cookie to protect forms, and browser local storage to remember the light or dark theme. We do not use advertising cookies or third-party analytics trackers.

## Third-party services

Pages load fonts from Google Fonts. The hosting provider processes requests to serve the site. No business records are sent to advertising or analytics providers.

## Access and retention

Access is limited to authorised users. Records are retained while they are needed for business, accounting, and legal purposes. Backups are stored securely and kept for a limited period.

## Your choices

To request access, correction, or deletion of your personal data, contact us by email. We will respond after verifying the request.

## Contact

- Email: {contact_email()}
- [Contact page]({base}/contact/)

## Links

- [About]({base}/about/)
- [Documentation]({base}/docs/)
"""


def _docs_markdown():
    base = base_url()
    return f"""# {PRODUCT_NAME} API Documentation

{PRODUCT_NAME} is the construction business management system for Shri Raj Construction & Building Materials Supplier. This page documents the public, machine-readable interfaces for developers and AI agents.

## Public endpoints

- `GET /llms.txt`: agent guidance and product overview.
- `GET /sitemap.xml`: XML sitemap of public pages.
- `GET /robots.txt`: crawler rules.
- `POST /mcp`: MCP JSON-RPC endpoint over Streamable HTTP.
- `GET /mcp/server-card`: MCP Server Card for pre-connection discovery.
- `GET /.well-known/ai-catalog.json`: AI Catalog that points to the Server Card.
- `GET /about/`, `GET /contact/`, `GET /privacy/`: trust pages.

## Authentication

The business application itself is private. Pages under `/labour/`, `/ledger/`, `/trips/`, `/vehicles/`, `/expenses/`, `/customers/`, and `/reports/` require an account. The public endpoints above expose only product information and read-only tools; they do not return customer, payment, or labour records.

## MCP server

The MCP server uses the Streamable HTTP transport at `{base}/mcp`. It supports protocol version {MCP_PROTOCOL_VERSION} and exposes read-only tools:

- `get_site_overview`: public overview of the product and the business.
- `list_public_resources`: links to documentation and discovery files.
- `get_contact_details`: public contact and support details.

The Server Card is available at `{base}/mcp/server-card`.

## Source code

The application source is published at {github_url()}. The organisation page is {github_org_url()}.

## Links

- [MCP server page]({base}/mcp)
- [llms.txt]({base}/llms.txt)
- [Sitemap]({base}/sitemap.xml)
"""


def _mcp_markdown():
    base = base_url()
    return f"""# {PRODUCT_NAME} MCP Server

The {PRODUCT_NAME} MCP server exposes public, read-only tools over the Model Context Protocol (MCP). It lets AI agents discover what {PRODUCT_NAME} does and where its public documentation lives.

## Endpoint

- URL: `{base}/mcp`
- Transport: Streamable HTTP
- Protocol version: {MCP_PROTOCOL_VERSION}
- Requests: JSON-RPC 2.0 over HTTP POST
- Authentication: none for the public read-only tools

## Tools

- `get_site_overview`: returns a public overview of {PRODUCT_NAME} and the business.
- `list_public_resources`: returns links to documentation and discovery files.
- `get_contact_details`: returns public contact and support details.

## Example request

```json
{{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}}
```

## Discovery

- Server Card: `{base}/mcp/server-card`
- AI Catalog: `{base}/.well-known/ai-catalog.json`
- Documentation: `{base}/docs/`

## Links

- [Documentation]({base}/docs/)
- [llms.txt]({base}/llms.txt)
- [Sitemap]({base}/sitemap.xml)
"""


_MARKDOWN_PATHS = {
    "/": _home_markdown,
    "/login": _home_markdown,
    "/about": _about_markdown,
    "/contact": _contact_markdown,
    "/privacy": _privacy_markdown,
    "/docs": _docs_markdown,
    "/mcp": _mcp_markdown,
}


def _media_quality(header, media_type):
    exact = None
    subtype = None
    any_type = None
    major = media_type.split("/", 1)[0]
    for part in header.split(","):
        token = part.strip()
        if not token:
            continue
        pieces = token.split(";")
        token_type = pieces[0].strip().lower()
        quality = 1.0
        for piece in pieces[1:]:
            piece = piece.strip()
            if piece.lower().startswith("q="):
                try:
                    quality = float(piece[2:])
                except ValueError:
                    quality = 0.0
        if token_type == media_type:
            exact = max(exact or 0.0, quality)
        elif token_type == f"{major}/*":
            subtype = max(subtype or 0.0, quality)
        elif token_type == "*/*":
            any_type = max(any_type or 0.0, quality)
    if exact is not None:
        return exact
    if subtype is not None:
        return subtype
    if any_type is not None:
        return any_type
    return 0.0


def prefers_markdown(request):
    header = request.headers.get("Accept", "")
    if "text/markdown" not in header.lower():
        return False
    markdown_quality = _media_quality(header, "text/markdown")
    html_quality = _media_quality(header, "text/html")
    return markdown_quality > 0 and markdown_quality > html_quality


def markdown_response(body, status=200):
    response = HttpResponse(
        body,
        status=status,
        content_type="text/markdown; charset=utf-8",
    )
    patch_vary_headers(response, ("Accept",))
    return response


def _json_error(code, message, resolution_hint, status=400):
    response = JsonResponse(
        {
            "error": {
                "code": code,
                "message": message,
                "resolution_hint": resolution_hint,
            }
        },
        status=status,
    )
    response["Cache-Control"] = "no-store"
    return _cors(response, methods="GET, OPTIONS")


def _api_response(payload):
    response = JsonResponse(payload, json_dumps_params={"ensure_ascii": False})
    response["Cache-Control"] = "public, max-age=3600"
    return _cors(response, methods="GET, OPTIONS")


def _openapi_response(description, schema_name):
    return {
        "description": description,
        "content": {
            "application/json": {
                "schema": {"$ref": f"#/components/schemas/{schema_name}"}
            }
        },
    }


def _openapi_payload():
    base = base_url()
    method_error = _openapi_response("Method not allowed.", "ErrorV1")
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Business Insights API",
            "version": "1.0.0",
            "description": (
                "Public, read-only HTTP API for Business Insights. It exposes "
                "product information only; no authentication or API key is "
                "required, and no customer, payment, or labour records are "
                "available."
            ),
        },
        "servers": [{"url": base, "description": "Production site"}],
        "paths": {
            "/api/v1/site": {
                "get": {
                    "operationId": "get_site_overview_v1",
                    "summary": "Get public site overview",
                    "description": (
                        "Return the public product name, business name, description, "
                        "site URLs, access note, and module list. No credentials "
                        "are required."
                    ),
                    "parameters": [],
                    "responses": {
                        "200": _openapi_response("Public site overview.", "SiteOverviewV1"),
                        "405": method_error,
                    },
                }
            },
            "/api/v1/resources": {
                "get": {
                    "operationId": "list_public_resources_v1",
                    "summary": "List public resources",
                    "description": (
                        "List the public documentation, discovery files, MCP server, "
                        "and OpenAPI specification for this site."
                    ),
                    "parameters": [],
                    "responses": {
                        "200": _openapi_response("Public resource list.", "ResourceListV1"),
                        "405": method_error,
                    },
                }
            },
            "/api/v1/contact": {
                "get": {
                    "operationId": "get_contact_details_v1",
                    "summary": "Get public contact details",
                    "description": (
                        "Return the public support email, GitHub links, and business "
                        "region. No private contact records are exposed."
                    ),
                    "parameters": [],
                    "responses": {
                        "200": _openapi_response("Public contact details.", "ContactDetailsV1"),
                        "405": method_error,
                    },
                }
            },
        },
        "components": {
            "schemas": {
                "SiteOverviewV1": {
                    "type": "object",
                    "required": [
                        "product",
                        "name",
                        "description",
                        "url",
                        "login_url",
                        "access",
                        "modules",
                    ],
                    "properties": {
                        "product": {"type": "string"},
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "url": {"type": "string", "format": "uri"},
                        "login_url": {"type": "string", "format": "uri"},
                        "access": {"type": "string"},
                        "modules": {"type": "array", "items": {"type": "string"}},
                    },
                },
                "PublicResourceV1": {
                    "type": "object",
                    "required": ["title", "url", "type"],
                    "properties": {
                        "title": {"type": "string"},
                        "url": {"type": "string", "format": "uri"},
                        "type": {"type": "string"},
                    },
                },
                "ResourceListV1": {
                    "type": "object",
                    "required": ["resources"],
                    "properties": {
                        "resources": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/PublicResourceV1"
                            },
                        }
                    },
                },
                "ContactDetailsV1": {
                    "type": "object",
                    "required": ["email", "github", "github_org", "address"],
                    "properties": {
                        "email": {"type": "string", "format": "email"},
                        "github": {"type": "string", "format": "uri"},
                        "github_org": {"type": "string", "format": "uri"},
                        "address": {
                            "type": "object",
                            "required": ["region", "country"],
                            "properties": {
                                "region": {"type": "string"},
                                "country": {"type": "string"},
                            },
                        },
                    },
                },
                "ErrorV1": {
                    "type": "object",
                    "required": ["error"],
                    "properties": {
                        "error": {
                            "type": "object",
                            "required": ["code", "message", "resolution_hint"],
                            "properties": {
                                "code": {"type": "string"},
                                "message": {"type": "string"},
                                "resolution_hint": {"type": "string"},
                            },
                        }
                    },
                },
            }
        },
    }


def _require_get(request, path):
    if request.method in ("GET", "HEAD"):
        return None
    return _json_error(
        "method_not_allowed",
        "Only GET and HEAD are allowed for this endpoint.",
        f"Send a GET request to {path}.",
        status=405,
    )


@csrf_exempt
def openapi_spec(request):
    error = _require_get(request, "/openapi.json")
    if error:
        return error
    return _api_response(_openapi_payload())


@csrf_exempt
def api_site(request):
    error = _require_get(request, "/api/v1/site")
    if error:
        return error
    base = base_url()
    return _api_response(
        {
            "product": PRODUCT_NAME,
            "name": SITE_NAME,
            "description": SITE_DESCRIPTION,
            "url": f"{base}/",
            "login_url": f"{base}/login/",
            "access": "Private application; public read-only API only.",
            "modules": [
                "trips",
                "vehicles",
                "customers",
                "payments",
                "expenses",
                "labour",
                "ledger",
                "reports",
            ],
        }
    )


@csrf_exempt
def api_resources(request):
    error = _require_get(request, "/api/v1/resources")
    if error:
        return error
    base = base_url()
    return _api_response(
        {
            "resources": [
                {
                    "title": "Documentation",
                    "url": f"{base}/docs/",
                    "type": "text/html",
                },
                {
                    "title": "MCP server",
                    "url": f"{base}/mcp",
                    "type": "text/html",
                },
                {
                    "title": "OpenAPI specification",
                    "url": f"{base}/openapi.json",
                    "type": "application/json",
                },
                {
                    "title": "llms.txt",
                    "url": f"{base}/llms.txt",
                    "type": "text/plain",
                },
                {
                    "title": "Sitemap",
                    "url": f"{base}/sitemap.xml",
                    "type": "application/xml",
                },
            ]
        }
    )


@csrf_exempt
def api_contact(request):
    error = _require_get(request, "/api/v1/contact")
    if error:
        return error
    return _api_response(
        {
            "email": contact_email(),
            "github": github_url(),
            "github_org": github_org_url(),
            "address": {
                "region": ADDRESS_REGION,
                "country": ADDRESS_COUNTRY,
            },
        }
    )


@csrf_exempt
def api_catalog(request):
    error = _require_get(request, "/.well-known/api-catalog.json")
    if error:
        return error
    return _api_response(
        {
            "specVersion": "1.0",
            "entries": [
                {
                    "identifier": "urn:air:sahillwaghmare.pythonanywhere.com:openapi:business-insights",
                    "type": "application/openapi+json",
                    "url": f"{base_url()}/openapi.json",
                }
            ],
        }
    )


class AgentNegotiationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        normalized = request.path.rstrip("/") or "/"
        if (
            request.method in ("GET", "HEAD")
            and normalized in _MARKDOWN_PATHS
            and prefers_markdown(request)
        ):
            return markdown_response(_MARKDOWN_PATHS[normalized]())
        response = self.get_response(request)
        if request.method in ("GET", "HEAD") and normalized in _MARKDOWN_PATHS:
            patch_vary_headers(response, ("Accept",))
        return response


def page_not_found(request, exception):
    if request.path.startswith("/api/v1/"):
        return _json_error(
            "not_found",
            "Unknown API endpoint.",
            "Use /api/v1/site, /api/v1/resources, or /api/v1/contact.",
            status=404,
        )
    if prefers_markdown(request):
        base = base_url()
        path = request.path.replace("`", "\\`")
        body = f"""# Page not found

The page `{path}` does not exist on this site. The server returned HTTP 404.

Start from one of these public resources:

- [Documentation]({base}/docs/)
- [Sitemap]({base}/sitemap.xml)
- [llms.txt]({base}/llms.txt)
- [Home]({base}/login/)
"""
        return markdown_response(body, status=404)
    response = default_page_not_found(request, exception)
    patch_vary_headers(response, ("Accept",))
    return response


def sitemap_xml(request):
    base = base_url()
    lastmod = date.today().isoformat()
    pages = [
        ("/login/", "weekly", "1.0"),
        ("/docs/", "monthly", "0.8"),
        ("/openapi.json", "monthly", "0.8"),
        ("/mcp", "monthly", "0.8"),
        ("/about/", "monthly", "0.5"),
        ("/contact/", "monthly", "0.5"),
        ("/privacy/", "yearly", "0.3"),
    ]
    urls = []
    for path, changefreq, priority in pages:
        urls.append(
            "  <url>\n"
            f"    <loc>{base}{path}</loc>\n"
            f"    <lastmod>{lastmod}</lastmod>\n"
            f"    <changefreq>{changefreq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            "  </url>"
        )
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls)
        + "\n</urlset>\n"
    )
    return HttpResponse(body, content_type="application/xml; charset=utf-8")


def robots_txt(request):
    base = base_url()
    body = f"""User-agent: *
Allow: /$
Allow: /login/
Allow: /docs
Allow: /mcp
Allow: /about/
Allow: /contact/
Allow: /privacy/
Allow: /llms.txt
Allow: /sitemap.xml
Allow: /robots.txt
Allow: /api/v1/
Disallow: /api/customer-search/
Disallow: /management-portal-x99/
Disallow: /labour/
Disallow: /ledger/
Disallow: /trips/
Disallow: /vehicles/
Disallow: /expenses/
Disallow: /customers/
Disallow: /staff/
Disallow: /reports/
Disallow: /admin-reauth/
Disallow: /__jserr__/

Sitemap: {base}/sitemap.xml
"""
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


def llms_txt(request):
    base = base_url()
    body = f"""# {PRODUCT_NAME} — {SITE_NAME}

> {SITE_DESCRIPTION}

## What this site is

{PRODUCT_NAME} is a private, account-based business management system for a construction and building-materials supply business. The public site provides product information, documentation, trust pages, and machine-readable discovery for developers and AI agents.

## When to use this

Use this site when you need to:

- Explain what {PRODUCT_NAME} does and which business processes it covers.
- Find the public documentation for developers and AI agents.
- Connect to the read-only MCP server to inspect public product information.
- Find contact details, trust pages, or the source repository.

Do not use this site to retrieve customer, payment, expense, or labour records. Those records require an authorised account and are not exposed through public endpoints.

## Public resources

- [Documentation]({base}/docs/): API and developer documentation.
- [OpenAPI specification]({base}/openapi.json): machine-readable OpenAPI 3.1 description of the public API.
- [API catalog]({base}/.well-known/api-catalog.json): domain-level catalog that points to the OpenAPI specification.
- [Public read-only API]({base}/api/v1/site): GET-only JSON endpoints for site, resources, and contact details.
- [MCP server]({base}/mcp): Streamable HTTP MCP endpoint.
- [MCP Server Card]({base}/mcp/server-card): server metadata for discovery.
- [AI Catalog]({base}/.well-known/ai-catalog.json): domain-level AI discovery.
- [Sitemap]({base}/sitemap.xml): public URLs with lastmod dates.
- [About]({base}/about/): business and product background.
- [Contact]({base}/contact/): support and business contact details.
- [Privacy]({base}/privacy/): data handling and cookie information.

## API

- `GET /api/v1/site`, `GET /api/v1/resources`, and `GET /api/v1/contact` return public JSON only.
- `GET /openapi.json` publishes the OpenAPI 3.1 specification for those endpoints.
- No API key or account is required for the public endpoints; they never expose business records.
- Errors are JSON objects with `code`, `message`, and `resolution_hint` fields.
- `POST /mcp` accepts JSON-RPC 2.0 requests over Streamable HTTP.
- Supported methods: `initialize`, `ping`, `tools/list`, and `tools/call`.
- Public tools: `get_site_overview`, `list_public_resources`, `get_contact_details`.
- Protocol version: {MCP_PROTOCOL_VERSION}.
- The private business application requires a login and is not a public API.

## Contact

- Email: {contact_email()}
- GitHub: {github_url()}
- Location: Vidarbha, Maharashtra, India

## Optional

- [GitHub organisation]({github_org_url()})
- [GitHub repository]({github_url()})
"""
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


def about_page(request):
    return render(request, "public/about.html", {"canonical_path": "/about/"})


def contact_page(request):
    return render(request, "public/contact.html", {"canonical_path": "/contact/"})


def privacy_page(request):
    return render(request, "public/privacy.html", {"canonical_path": "/privacy/"})


def docs_page(request):
    return render(request, "public/docs.html", {"canonical_path": "/docs/"})


def _cors(response, methods="GET, POST, OPTIONS"):
    response["Access-Control-Allow-Origin"] = "*"
    response["Access-Control-Allow-Methods"] = methods
    response["Access-Control-Allow-Headers"] = (
        "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version"
    )
    response["Access-Control-Expose-Headers"] = "Mcp-Session-Id, ETag"
    return response


def _card_cors(response):
    response["Access-Control-Allow-Origin"] = "*"
    response["Access-Control-Allow-Methods"] = "GET"
    response["Access-Control-Allow-Headers"] = "Content-Type, If-None-Match"
    response["Access-Control-Expose-Headers"] = "ETag"
    return response


def _server_card_payload():
    base = base_url()
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json",
        "name": MCP_SERVER_CARD_NAME,
        "title": f"{PRODUCT_NAME} MCP Server",
        "description": (
            "Public read-only MCP tools for the Business Insights construction "
            "management system."
        ),
        "version": MCP_SERVER_VERSION,
        "websiteUrl": f"{base}/mcp",
        "repository": {
            "source": "github",
            "url": github_url(),
        },
        "remotes": [
            {
                "type": "streamable-http",
                "url": f"{base}/mcp",
                "supportedProtocolVersions": MCP_SUPPORTED_VERSIONS,
            }
        ],
        "icons": [
            {
                "src": f"{base}/static/icons/icon-512.svg",
                "mimeType": "image/svg+xml",
                "sizes": ["any"],
            }
        ],
    }


def _server_card_response(request, content_type="application/mcp-server-card+json"):
    body = json.dumps(_server_card_payload(), ensure_ascii=False, indent=2).encode(
        "utf-8"
    )
    etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponse(status=304)
    else:
        response = HttpResponse(body, content_type=content_type)
        response["ETag"] = etag
    response["Cache-Control"] = "public, max-age=3600"
    return _card_cors(response)


def mcp_server_card(request):
    return _server_card_response(request)


def mcp_server_card_legacy(request):
    return _server_card_response(request, content_type="application/json")


def ai_catalog(request):
    base = base_url()
    payload = {
        "specVersion": "1.0",
        "entries": [
            {
                "identifier": "urn:air:sahillwaghmare.pythonanywhere.com:mcp:business-insights",
                "type": "application/mcp-server-card+json",
                "url": f"{base}/mcp/server-card",
            }
        ],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponse(status=304)
    else:
        response = HttpResponse(body, content_type="application/ai-catalog+json")
        response["ETag"] = etag
    response["Cache-Control"] = "public, max-age=3600"
    return _card_cors(response)


def mcp_manifest_legacy(request):
    base = base_url()
    payload = {
        "name": MCP_SERVER_NAME,
        "description": (
            "Public read-only MCP tools for the Business Insights construction "
            "management system."
        ),
        "version": MCP_SERVER_VERSION,
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "transport": {
            "type": "streamable-http",
            "url": f"{base}/mcp",
        },
        "capabilities": {"tools": {"listChanged": False}},
        "tools": MCP_TOOLS,
    }
    response = JsonResponse(payload)
    response["Cache-Control"] = "public, max-age=3600"
    return _cors(response)


def _tool_payload(name):
    base = base_url()
    if name == "get_site_overview":
        return {
            "name": PRODUCT_NAME,
            "siteName": SITE_NAME,
            "description": SITE_DESCRIPTION,
            "url": f"{base}/",
            "loginUrl": f"{base}/login/",
            "modules": [
                "trips",
                "vehicles",
                "customers",
                "payments",
                "expenses",
                "labour",
                "ledger",
                "reports",
            ],
            "access": "Private application; public read-only tools only.",
        }
    if name == "list_public_resources":
        return {
            "resources": [
                {"title": "Documentation", "url": f"{base}/docs/"},
                {"title": "MCP server", "url": f"{base}/mcp"},
                {"title": "MCP Server Card", "url": f"{base}/mcp/server-card"},
                {
                    "title": "AI Catalog",
                    "url": f"{base}/.well-known/ai-catalog.json",
                },
                {"title": "Sitemap", "url": f"{base}/sitemap.xml"},
                {"title": "llms.txt", "url": f"{base}/llms.txt"},
                {"title": "About", "url": f"{base}/about/"},
                {"title": "Contact", "url": f"{base}/contact/"},
                {"title": "Privacy", "url": f"{base}/privacy/"},
            ]
        }
    if name == "get_contact_details":
        return {
            "email": contact_email(),
            "github": github_url(),
            "githubOrganisation": github_org_url(),
            "address": {
                "region": ADDRESS_REGION,
                "country": ADDRESS_COUNTRY,
            },
            "support": "Contact the administrator for account access.",
        }
    return None


def _jsonrpc_result(request_id, result):
    return _cors(JsonResponse({"jsonrpc": "2.0", "id": request_id, "result": result}))


def _jsonrpc_error(request_id, code, message, status=200):
    return _cors(
        JsonResponse(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": code, "message": message},
            },
            status=status,
        )
    )


@csrf_exempt
def mcp_endpoint(request):
    if request.method == "OPTIONS":
        return _cors(HttpResponse(status=204))
    if request.method in ("GET", "HEAD"):
        if "text/event-stream" in request.headers.get("Accept", ""):
            response = JsonResponse(
                {"error": "SSE streams are not supported; use HTTP POST."},
                status=405,
            )
            response["Allow"] = "POST, OPTIONS"
            return _cors(response)
        return mcp_page(request)
    if request.method != "POST":
        response = JsonResponse({"error": "Method not allowed."}, status=405)
        response["Allow"] = "POST, OPTIONS"
        return _cors(response)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _jsonrpc_error(None, -32700, "Parse error", status=400)

    if isinstance(payload, list):
        return _jsonrpc_error(None, -32600, "Batch requests are not supported")
    if not isinstance(payload, dict):
        return _jsonrpc_error(None, -32600, "Invalid Request")

    request_id = payload.get("id")
    method = payload.get("method")
    if payload.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return _jsonrpc_error(request_id, -32600, "Invalid Request")

    if method.startswith("notifications/"):
        return _cors(HttpResponse(status=202))

    if method == "initialize":
        params = payload.get("params")
        requested_version = None
        if isinstance(params, dict):
            requested_version = params.get("protocolVersion")
        version = (
            requested_version
            if requested_version in MCP_SUPPORTED_VERSIONS
            else MCP_PROTOCOL_VERSION
        )
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {
                "name": MCP_SERVER_NAME,
                "title": f"{PRODUCT_NAME} MCP Server",
                "version": MCP_SERVER_VERSION,
            },
            "instructions": (
                "Public read-only tools for Business Insights. Use "
                "get_site_overview, list_public_resources, and "
                "get_contact_details. Business records require an authorised "
                "account and are not available through this server."
            ),
        }
        return _jsonrpc_result(request_id, result)

    if method == "ping":
        return _jsonrpc_result(request_id, {})

    if method == "tools/list":
        return _jsonrpc_result(request_id, {"tools": MCP_TOOLS})

    if method == "tools/call":
        params = payload.get("params")
        if not isinstance(params, dict):
            return _jsonrpc_error(request_id, -32602, "Invalid params")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _jsonrpc_error(request_id, -32602, "Invalid params")
        result_payload = _tool_payload(name)
        if result_payload is None:
            return _jsonrpc_error(request_id, -32602, f"Unknown tool: {name}")
        result = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        result_payload, ensure_ascii=False, indent=2
                    ),
                }
            ],
            "isError": False,
        }
        return _jsonrpc_result(request_id, result)

    return _jsonrpc_error(request_id, -32601, f"Method not found: {method}")


def mcp_page(request):
    return render(request, "public/mcp.html", {"canonical_path": "/mcp"})
