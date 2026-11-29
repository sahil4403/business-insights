import json

from django.conf import settings
from django.utils.safestring import mark_safe

SITE_NAME = "Shri Raj Construction & Building Materials Supplier"
PRODUCT_NAME = "Business Insights"
SITE_DESCRIPTION = (
    "Business Insights is the internal business management system for "
    "Shri Raj Construction & Building Materials Supplier. It tracks trips, "
    "vehicles, customers, payments, expenses, labour wages, and ledgers for a "
    "construction and building-materials supply business."
)
SITE_KEYWORDS = (
    "Business Insights, construction management software, building materials supplier, "
    "trip management, vehicle management, customer ledger, payment tracking, "
    "expense tracking, labour management, rozi, business reporting"
)
ADDRESS_REGION = "Maharashtra"
ADDRESS_COUNTRY = "IN"
MCP_PROTOCOL_VERSION = "2025-06-18"
MCP_SUPPORTED_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
MCP_SERVER_NAME = "business-insights"
MCP_SERVER_VERSION = "1.0.0"
MCP_SERVER_CARD_NAME = "sahillwaghmare.pythonanywhere.com/business-insights"


def base_url():
    return getattr(
        settings,
        "PUBLIC_SITE_URL",
        "https://sahillwaghmare.pythonanywhere.com",
    ).rstrip("/")


def contact_email():
    return getattr(
        settings,
        "PUBLIC_CONTACT_EMAIL",
        "sahil4403@users.noreply.github.com",
    )


def github_url():
    return getattr(
        settings,
        "PUBLIC_GITHUB_URL",
        "https://github.com/sahil4403/business-insights",
    )


def github_org_url():
    return getattr(
        settings,
        "PUBLIC_GITHUB_ORG_URL",
        "https://github.com/sahil4403",
    )


def jsonld_payload():
    base = base_url()
    email = contact_email()
    repo = github_url()
    org = github_org_url()
    org_id = f"{base}/#organization"
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Organization",
                "@id": org_id,
                "name": SITE_NAME,
                "url": f"{base}/",
                "logo": f"{base}/static/icons/icon-512.svg",
                "description": SITE_DESCRIPTION,
                "email": email,
                "knowsAbout": [
                    "Business Insights",
                    "construction business management",
                    "building materials supply",
                    "trip management",
                    "vehicle management",
                    "customer ledger",
                    "payment tracking",
                    "expense tracking",
                    "labour management",
                ],
                "contactPoint": [
                    {
                        "@type": "ContactPoint",
                        "contactType": "customer support",
                        "email": email,
                        "url": f"{base}/contact/",
                        "availableLanguage": ["en", "hi"],
                    }
                ],
                "address": {
                    "@type": "PostalAddress",
                    "addressRegion": ADDRESS_REGION,
                    "addressCountry": ADDRESS_COUNTRY,
                },
                "sameAs": [repo, org],
            },
            {
                "@type": "SoftwareApplication",
                "@id": f"{base}/#software",
                "name": PRODUCT_NAME,
                "applicationCategory": "BusinessApplication",
                "applicationSubCategory": "Construction management",
                "operatingSystem": "Web",
                "url": f"{base}/login/",
                "description": SITE_DESCRIPTION,
                "keywords": SITE_KEYWORDS,
                "author": {"@id": org_id},
                "publisher": {"@id": org_id},
                "sameAs": [repo],
                "featureList": [
                    "Trip management for tractors, Hyva trucks, and JCB machines",
                    "Customer ledgers, payments, and outstanding statements",
                    "Expense tracking and payment reports",
                    "Vehicle records and document expiry alerts",
                    "Labour wages, rozi, advances, holidays, and settlements",
                ],
            },
            {
                "@type": "Service",
                "@id": f"{base}/#service",
                "name": f"{PRODUCT_NAME} trip management",
                "serviceType": [
                    "Construction business management",
                    "Trip management",
                    "Customer ledger management",
                ],
                "description": (
                    "Construction business management and trip management software "
                    "for Shri Raj Construction & Building Materials Supplier."
                ),
                "provider": {"@id": org_id},
                "url": f"{base}/login/",
            },
            {
                "@type": "WebSite",
                "@id": f"{base}/#website",
                "url": f"{base}/",
                "name": f"{PRODUCT_NAME} — {SITE_NAME}",
                "description": SITE_DESCRIPTION,
                "publisher": {"@id": org_id},
                "inLanguage": "en",
            },
        ],
    }


def jsonld_text():
    return mark_safe(json.dumps(jsonld_payload(), ensure_ascii=False, indent=2))
