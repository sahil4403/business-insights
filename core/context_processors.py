from core.public_site import (
    PRODUCT_NAME,
    SITE_DESCRIPTION,
    SITE_KEYWORDS,
    SITE_NAME,
    base_url,
    contact_email,
    github_org_url,
    github_url,
    jsonld_text,
)


def public_site(request):
    return {
        "site_url": base_url(),
        "site_name": SITE_NAME,
        "product_name": PRODUCT_NAME,
        "site_description": SITE_DESCRIPTION,
        "site_keywords": SITE_KEYWORDS,
        "contact_email": contact_email(),
        "github_url": github_url(),
        "github_org_url": github_org_url(),
        "site_jsonld": jsonld_text(),
    }
