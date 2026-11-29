import json
import re

from django.test import Client, TestCase


class OpenApiSpecTests(TestCase):
    def test_openapi_spec_is_published_as_json(self):
        response = self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        spec = response.json()
        self.assertTrue(spec["openapi"].startswith("3.1"))
        self.assertIn("Business Insights API", spec["info"]["title"])
        self.assertEqual(
            spec["servers"][0]["url"],
            "https://sahillwaghmare.pythonanywhere.com",
        )
        self.assertIn("/api/v1/site", spec["paths"])

    def test_openapi_operations_are_self_describing(self):
        spec = self.client.get("/openapi.json").json()
        operation_ids = []
        for path, methods in spec["paths"].items():
            for method, operation in methods.items():
                if method == "parameters":
                    continue
                operation_ids.append(operation["operationId"])
                self.assertTrue(operation["description"])
                self.assertIn("200", operation["responses"])
                self.assertIn(
                    "application/json",
                    operation["responses"]["200"]["content"],
                )
                self.assertIn(
                    "$ref",
                    operation["responses"]["200"]["content"]["application/json"][
                        "schema"
                    ],
                )
        self.assertEqual(len(operation_ids), len(set(operation_ids)))
        self.assertIn("get_site_overview_v1", operation_ids)
        self.assertIn("list_public_resources_v1", operation_ids)
        self.assertIn("get_contact_details_v1", operation_ids)
        for name in (
            "SiteOverviewV1",
            "PublicResourceV1",
            "ResourceListV1",
            "ContactDetailsV1",
            "ErrorV1",
        ):
            self.assertIn(name, spec["components"]["schemas"])


class PublicApiTests(TestCase):
    def test_site_endpoint_returns_public_overview(self):
        response = self.client.get("/api/v1/site")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        payload = response.json()
        self.assertEqual(payload["product"], "Business Insights")
        self.assertEqual(
            payload["name"],
            "Shri Raj Construction & Building Materials Supplier",
        )
        self.assertEqual(payload["url"], "https://sahillwaghmare.pythonanywhere.com/")
        self.assertEqual(
            payload["login_url"],
            "https://sahillwaghmare.pythonanywhere.com/login/",
        )
        self.assertEqual(payload["modules"], [
            "trips",
            "vehicles",
            "customers",
            "payments",
            "expenses",
            "labour",
            "ledger",
            "reports",
        ])

    def test_resources_endpoint_lists_discovery_paths(self):
        response = self.client.get("/api/v1/resources")
        self.assertEqual(response.status_code, 200)
        resources = response.json()["resources"]
        self.assertTrue(resources)
        for resource in resources:
            self.assertIn("title", resource)
            self.assertIn("url", resource)
            self.assertIn("type", resource)
        urls = [resource["url"] for resource in resources]
        self.assertIn("https://sahillwaghmare.pythonanywhere.com/docs/", urls)
        self.assertIn("https://sahillwaghmare.pythonanywhere.com/openapi.json", urls)

    def test_contact_endpoint_returns_only_public_details(self):
        response = self.client.get("/api/v1/contact")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["email"], "sahil4403@users.noreply.github.com")
        self.assertEqual(
            payload["github"],
            "https://github.com/sahil4403/business-insights",
        )
        self.assertEqual(payload["address"]["region"], "Maharashtra")
        self.assertEqual(payload["address"]["country"], "IN")

    def test_api_get_responses_are_cacheable_and_cors_enabled(self):
        response = self.client.get("/api/v1/site")
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        self.assertIn("max-age=", response["Cache-Control"])

    def test_api_post_returns_json_method_error(self):
        response = self.client.post("/api/v1/site")
        self.assertEqual(response.status_code, 405)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        error = response.json()["error"]
        self.assertEqual(error["code"], "method_not_allowed")
        self.assertTrue(error["message"])
        self.assertTrue(error["resolution_hint"])

    def test_public_json_endpoints_reject_post_without_csrf_failure(self):
        csrf_client = Client(enforce_csrf_checks=True)
        paths = (
            "/openapi.json",
            "/.well-known/api-catalog.json",
            "/api/v1/site",
            "/api/v1/resources",
            "/api/v1/contact",
        )
        for path in paths:
            with self.subTest(path=path):
                response = csrf_client.post(path)
                self.assertEqual(response.status_code, 405)
                self.assertTrue(response["Content-Type"].startswith("application/json"))
                self.assertEqual(
                    response.json()["error"]["code"], "method_not_allowed"
                )

    def test_public_api_endpoints_accept_head_requests(self):
        for path in ("/api/v1/site", "/api/v1/resources", "/api/v1/contact"):
            with self.subTest(path=path):
                response = self.client.head(path)
                self.assertEqual(response.status_code, 200)

    def test_unknown_api_path_returns_json_not_found(self):
        response = self.client.get("/api/v1/not-a-real-endpoint")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(response["Content-Type"].startswith("application/json"))
        error = response.json()["error"]
        self.assertEqual(error["code"], "not_found")
        self.assertTrue(error["message"])
        self.assertTrue(error["resolution_hint"])

    def test_unknown_api_path_never_returns_html(self):
        response = self.client.get(
            "/api/v1/not-a-real-endpoint", HTTP_ACCEPT="text/html"
        )
        self.assertTrue(response["Content-Type"].startswith("application/json"))


class ApiDiscoveryTests(TestCase):
    def test_api_catalog_points_to_openapi_spec(self):
        response = self.client.get("/.well-known/api-catalog.json")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["specVersion"], "1.0")
        urls = [entry["url"] for entry in payload["entries"]]
        self.assertIn(
            "https://sahillwaghmare.pythonanywhere.com/openapi.json", urls
        )

    def test_llms_txt_links_openapi_and_public_api(self):
        body = self.client.get("/llms.txt").content.decode()
        self.assertIn("/openapi.json", body)
        self.assertIn("/.well-known/api-catalog.json", body)
        self.assertIn("/api/v1/site", body)

    def test_docs_page_documents_openapi_and_api_endpoints(self):
        html = self.client.get("/docs/").content.decode()
        self.assertIn("/openapi.json", html)
        self.assertIn("/api/v1/site", html)
        self.assertIn("/api/v1/resources", html)
        self.assertIn("/api/v1/contact", html)

    def test_homepage_head_links_docs_and_openapi(self):
        html = self.client.get("/login/").content.decode()
        head = html.split("</head>", 1)[0]
        self.assertIn('rel="documentation"', head)
        self.assertIn('href="/docs/"', head)
        self.assertIn('rel="api-catalog"', head)
        self.assertIn('href="/openapi.json"', head)

    def test_robots_allows_public_api_but_disallows_private_api(self):
        body = self.client.get("/robots.txt").content.decode()
        self.assertIn("Allow: /api/v1/", body)
        self.assertIn("Disallow: /api/customer-search/", body)
        self.assertNotIn("Disallow: /api/\n", body)

    def test_sitemap_includes_openapi_spec(self):
        body = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("/openapi.json", body)


class BrandMetadataTests(TestCase):
    def test_service_type_and_brand_terms_in_jsonld(self):
        html = self.client.get("/login/").content.decode()
        match = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            html,
            flags=re.S,
        )
        self.assertIsNotNone(match)
        payload = json.loads(match.group(1))
        graph = payload["@graph"]
        service = next(node for node in graph if node["@type"] == "Service")
        self.assertIn("Trip management", service["serviceType"])
        self.assertIn("trip management", service["description"])
        organization = next(node for node in graph if node["@type"] == "Organization")
        self.assertIn("trip management", organization["knowsAbout"])
        self.assertIn('name="keywords"', html)
        self.assertIn("trip management", html)
