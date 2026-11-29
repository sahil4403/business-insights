import json
import re

from django.test import Client, TestCase


def _text_content(html):
    body = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S | re.I)
    body = re.sub(r"<style\b.*?</style>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    return re.sub(r"\s+", " ", body).strip()


class MarkdownNegotiationTests(TestCase):
    def test_homepage_markdown(self):
        response = self.client.get("/", HTTP_ACCEPT="text/markdown")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/markdown"))
        self.assertIn("accept", response["Vary"].lower())
        body = response.content.decode()
        self.assertTrue(body.startswith("# Business Insights"))
        self.assertIn("/docs/", body)
        self.assertIn("/mcp", body)

    def test_homepage_html_still_redirects_to_login(self):
        response = self.client.get("/", HTTP_ACCEPT="text/html")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/login/?next=/")

    def test_login_markdown(self):
        response = self.client.get("/login/", HTTP_ACCEPT="text/markdown")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/markdown"))
        self.assertIn("accept", response["Vary"].lower())
        self.assertIn("Business Insights", response.content.decode())

    def test_login_html_keeps_vary_accept(self):
        response = self.client.get("/login/", HTTP_ACCEPT="text/html")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        self.assertIn("accept", response["Vary"].lower())

    def test_markdown_quality_preference(self):
        response = self.client.get(
            "/login/",
            HTTP_ACCEPT="text/markdown;q=0.9, text/html;q=0.8",
        )
        self.assertTrue(response["Content-Type"].startswith("text/markdown"))
        response = self.client.get(
            "/login/",
            HTTP_ACCEPT="text/html;q=0.9, text/markdown;q=0.8",
        )
        self.assertTrue(response["Content-Type"].startswith("text/html"))


class NotFoundTests(TestCase):
    def test_404_markdown_body(self):
        response = self.client.get(
            "/__ora-404-probe-test",
            HTTP_ACCEPT="text/markdown",
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(response["Content-Type"].startswith("text/markdown"))
        self.assertIn("accept", response["Vary"].lower())
        body = response.content.decode()
        self.assertGreaterEqual(len(body), 20)
        self.assertIn("Page not found", body)
        self.assertTrue(
            "/docs/" in body or "/sitemap.xml" in body or "/llms.txt" in body
        )

    def test_404_html_body(self):
        response = self.client.get(
            "/__ora-404-probe-test",
            HTTP_ACCEPT="text/html",
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(response["Content-Type"].startswith("text/html"))
        self.assertIn("accept", response["Vary"].lower())


class DiscoveryFileTests(TestCase):
    def test_sitemap(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/xml", response["Content-Type"])
        body = response.content.decode()
        self.assertIn("<urlset", body)
        self.assertIn("<lastmod>", body)
        self.assertIn("/docs/", body)
        self.assertIn("/privacy/", body)

    def test_llms_txt(self):
        response = self.client.get("/llms.txt")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/plain", response["Content-Type"])
        body = response.content.decode()
        self.assertIn("# Business Insights", body)
        self.assertIn("## When to use this", body)
        self.assertIn("/mcp", body)
        self.assertIn("/docs/", body)

    def test_robots_txt(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/plain", response["Content-Type"])
        body = response.content.decode()
        self.assertIn("Sitemap:", body)
        self.assertIn("Disallow: /labour/", body)


class TrustPageTests(TestCase):
    def test_trust_pages_have_enough_content(self):
        for path in ("/about/", "/contact/", "/privacy/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertGreaterEqual(len(_text_content(html)), 500)
                self.assertIn('rel="canonical"', html)
                self.assertIn("application/ld+json", html)

    def test_docs_page(self):
        response = self.client.get("/docs/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Business Insights API Documentation", html)
        self.assertGreaterEqual(len(_text_content(html)), 500)

    def test_mcp_page(self):
        response = self.client.get("/mcp")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("Business Insights MCP Server", html)
        self.assertIn("POST", html)
        self.assertGreaterEqual(len(_text_content(html)), 500)


class HomepageMetadataTests(TestCase):
    def setUp(self):
        self.response = self.client.get("/login/")
        self.html = self.response.content.decode()

    def test_metadata_signals(self):
        self.assertIn('<html lang="en">', self.html)
        self.assertIn('rel="canonical"', self.html)
        self.assertIn('property="og:image"', self.html)
        self.assertIn('property="og:type"', self.html)
        self.assertIn('name="keywords"', self.html)

    def test_jsonld_identity(self):
        self.assertIn("application/ld+json", self.html)
        self.assertIn('"@type": "Organization"', self.html)
        self.assertIn('"@type": "SoftwareApplication"', self.html)
        self.assertIn("contactPoint", self.html)
        self.assertIn("PostalAddress", self.html)
        self.assertIn("Business Insights", self.html)
        self.assertIn("knowsAbout", self.html)

    def test_heading_order_and_content_ratio(self):
        first_heading = re.search(r"<h([1-6])\b", self.html)
        self.assertIsNotNone(first_heading)
        self.assertEqual(first_heading.group(1), "1")
        text = _text_content(self.html)
        self.assertGreaterEqual(len(text), 500)
        self.assertGreaterEqual(len(text) / max(len(self.html), 1), 0.05)


class McpServerTests(TestCase):
    def _post(self, payload):
        return self.client.post(
            "/mcp",
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_initialize(self):
        response = self._post(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(payload["result"]["serverInfo"]["name"], "business-insights")
        self.assertIn("tools", payload["result"]["capabilities"])

    def test_tools_list(self):
        response = self._post(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )
        payload = response.json()
        names = [tool["name"] for tool in payload["result"]["tools"]]
        self.assertEqual(
            names,
            [
                "get_site_overview",
                "list_public_resources",
                "get_contact_details",
            ],
        )

    def test_tool_call(self):
        response = self._post(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_site_overview", "arguments": {}},
            }
        )
        payload = response.json()
        self.assertFalse(payload["result"]["isError"])
        text = payload["result"]["content"][0]["text"]
        self.assertIn("Business Insights", text)
        self.assertIn("trips", text)

    def test_notification(self):
        response = self._post(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        self.assertEqual(response.status_code, 202)

    def test_unknown_method(self):
        response = self._post(
            {"jsonrpc": "2.0", "id": 4, "method": "unknown/method"}
        )
        payload = response.json()
        self.assertEqual(payload["error"]["code"], -32601)

    def test_cors_preflight(self):
        response = self.client.options("/mcp")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")

    def test_post_is_csrf_exempt(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            "/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"], {})

    def test_get_returns_docs_page(self):
        response = self.client.get("/mcp", HTTP_ACCEPT="text/html")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Business Insights MCP Server", response.content.decode())


class McpDiscoveryTests(TestCase):
    def test_server_card(self):
        response = self.client.get("/mcp/server-card")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response["Content-Type"].startswith("application/mcp-server-card+json")
        )
        payload = response.json()
        self.assertEqual(
            payload["$schema"],
            "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json",
        )
        self.assertEqual(
            payload["name"],
            "sahillwaghmare.pythonanywhere.com/business-insights",
        )
        self.assertEqual(payload["remotes"][0]["type"], "streamable-http")
        self.assertTrue(payload["remotes"][0]["url"].endswith("/mcp"))
        self.assertIn("ETag", response)
        self.assertIn("Access-Control-Allow-Origin", response)

    def test_server_card_etag(self):
        first = self.client.get("/mcp/server-card")
        second = self.client.get(
            "/mcp/server-card",
            HTTP_IF_NONE_MATCH=first["ETag"],
        )
        self.assertEqual(second.status_code, 304)

    def test_ai_catalog(self):
        response = self.client.get("/.well-known/ai-catalog.json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response["Content-Type"].startswith("application/ai-catalog+json")
        )
        payload = response.json()
        self.assertEqual(payload["specVersion"], "1.0")
        self.assertEqual(
            payload["entries"][0]["type"],
            "application/mcp-server-card+json",
        )
        self.assertTrue(payload["entries"][0]["url"].endswith("/mcp/server-card"))

    def test_legacy_mcp_manifest(self):
        response = self.client.get("/.well-known/mcp.json")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["transport"]["type"], "streamable-http")
        self.assertEqual(payload["protocolVersion"], "2025-06-18")
