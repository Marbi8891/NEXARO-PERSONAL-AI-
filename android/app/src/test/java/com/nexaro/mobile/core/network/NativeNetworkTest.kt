package com.nexaro.mobile.core.network

import okhttp3.Cookie
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionCookieJarTest {
    private val url = "https://nexaro.example.ts.net".toHttpUrl()

    @Test
    fun storesAndReturnsMatchingSessionCookie() {
        val jar = SessionCookieJar()
        val cookie = Cookie.parse(url, "nexaro_session=secret; Path=/; Secure; HttpOnly")!!

        jar.saveFromResponse(url, listOf(cookie))

        assertEquals(1, jar.loadForRequest(url).size)
        assertEquals("secret", jar.loadForRequest(url).single().value)
    }

    @Test
    fun clearRemovesSessionCookie() {
        val jar = SessionCookieJar()
        val cookie = Cookie.parse(url, "nexaro_session=secret; Path=/; Secure; HttpOnly")!!
        jar.saveFromResponse(url, listOf(cookie))

        jar.clear()

        assertTrue(jar.loadForRequest(url).isEmpty())
    }

    @Test
    fun expiredCookieIsNotReturned() {
        val jar = SessionCookieJar()
        val cookie = Cookie.Builder()
            .name("nexaro_session")
            .value("secret")
            .hostOnlyDomain(url.host)
            .path("/")
            .expiresAt(System.currentTimeMillis() - 1_000)
            .secure()
            .httpOnly()
            .build()

        jar.saveFromResponse(url, listOf(cookie))

        assertTrue(jar.loadForRequest(url).isEmpty())
    }
}

class ServerUrlValidationTest {
    @Test
    fun acceptsHttpsDomain() {
        val url = NexaroApi.normalizeServerUrl("https://nexaro.example.ts.net")
        assertTrue(url.isHttps)
        assertEquals("/", url.encodedPath)
    }

    @Test
    fun rejectsHttp() {
        assertThrows(IllegalArgumentException::class.java) {
            NexaroApi.normalizeServerUrl("http://nexaro.example.ts.net")
        }
    }

    @Test
    fun rejectsCredentialsAndPaths() {
        assertThrows(IllegalArgumentException::class.java) {
            NexaroApi.normalizeServerUrl("https://user:pass@nexaro.example.ts.net")
        }
        assertThrows(IllegalArgumentException::class.java) {
            NexaroApi.normalizeServerUrl("https://nexaro.example.ts.net/api")
        }
    }
}

class SseDataParserTest {
    @Test
    fun parsesBackendJsonDataEvent() {
        val parser = SseDataParser()

        assertNull(parser.acceptLine("""data: {"event":"token","content":"hola"}"""))
        val event = parser.acceptLine("")

        assertEquals("token", event?.optString("event"))
        assertEquals("hola", event?.optString("content"))
    }

    @Test
    fun joinsMultipleDataLinesAndIgnoresComments() {
        val parser = SseDataParser()
        parser.acceptLine(": keep-alive")
        parser.acceptLine("""data: {"event":"token",""")
        parser.acceptLine("""data: "content":"hola"}""")

        val event = parser.finish()

        assertEquals("token", event?.optString("event"))
        assertEquals("hola", event?.optString("content"))
    }

    @Test
    fun ignoresMalformedData() {
        val parser = SseDataParser()
        parser.acceptLine("data: not-json")

        assertNull(parser.finish())
        assertFalse(parser.finish() != null)
    }
}
