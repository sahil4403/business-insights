
"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
from django.views.generic import TemplateView
from authentication.views import staff_manage
from core import agentic
from core.views import custom_admin_login, js_error_beacon

handler404 = "core.agentic.page_not_found"

urlpatterns = [
    path("llms.txt", agentic.llms_txt, name="llms_txt"),
    path("robots.txt", agentic.robots_txt, name="robots_txt"),
    path("sitemap.xml", agentic.sitemap_xml, name="sitemap_xml"),
    path("about/", agentic.about_page, name="about"),
    path("about", agentic.about_page),
    path("contact/", agentic.contact_page, name="contact"),
    path("contact", agentic.contact_page),
    path("privacy/", agentic.privacy_page, name="privacy"),
    path("privacy", agentic.privacy_page),
    path("docs/", agentic.docs_page, name="docs"),
    path("docs", agentic.docs_page),
    path("openapi.json", agentic.openapi_spec, name="openapi_spec"),
    path(".well-known/api-catalog.json", agentic.api_catalog, name="api_catalog"),
    path("api/v1/site", agentic.api_site, name="api_v1_site"),
    path("api/v1/resources", agentic.api_resources, name="api_v1_resources"),
    path("api/v1/contact", agentic.api_contact, name="api_v1_contact"),
    path("mcp/server-card", agentic.mcp_server_card, name="mcp_server_card"),
    path("mcp/server-card/", agentic.mcp_server_card),
    path("server-card", agentic.mcp_server_card),
    path("server-card/", agentic.mcp_server_card),
    path(".well-known/ai-catalog.json", agentic.ai_catalog, name="ai_catalog"),
    path(".well-known/mcp.json", agentic.mcp_manifest_legacy, name="mcp_manifest_legacy"),
    path(
        ".well-known/mcp/server-card.json",
        agentic.mcp_server_card_legacy,
        name="mcp_server_card_legacy",
    ),
    path("mcp", agentic.mcp_endpoint, name="mcp"),
    path("mcp/", agentic.mcp_endpoint),

    path("management-portal-x99/login/", custom_admin_login, name='admin_login_custom'),
    path("management-portal-x99/", admin.site.urls),
    path("ledger/", include("ledger.urls")),
    path("expenses/", include("expenses.urls")),
    path("trips/", include("trips.urls")),
    path("vehicles/", include("vehicles.urls")),
    path("labour/", include("labour.urls")),
    path('login/', include('authentication.urls')),
    path("staff/", staff_manage, name='staff_manage'),
    path("__jserr__/", js_error_beacon, name='js_error_beacon'),
    # PWA: Service Worker & Offline page
    path('serviceworker.js', TemplateView.as_view(
        template_name='serviceworker.js',
        content_type='application/javascript'
    ), name='serviceworker'),
    path('offline/', TemplateView.as_view(template_name='offline.html'), name='offline'),
    path('', include('core.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
