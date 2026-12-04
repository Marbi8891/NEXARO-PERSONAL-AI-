package com.nexaro.mobile.core.network

import android.content.Context
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl

/**
 * Mantiene la cookie activa en memoria y delega su restauración cifrada al Keystore Android.
 * Sin Context (tests JVM), funciona solo en memoria.
 */
class SessionCookieJar(context: Context? = null) : CookieJar {
    private val cookies = mutableListOf<Cookie>()
    private val persistentStore = context?.applicationContext?.let(::EncryptedSessionCookieStore)

    @Synchronized
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        val now = System.currentTimeMillis()
        this.cookies.removeAll { it.expiresAt <= now }
        cookies.forEach { incoming ->
            this.cookies.removeAll { current ->
                current.name == incoming.name &&
                    current.domain == incoming.domain &&
                    current.path == incoming.path
            }
            if (incoming.expiresAt > now) {
                this.cookies.add(incoming)
                persistentStore?.save(incoming, url.host)
            } else if (incoming.name == "nexaro_session") {
                persistentStore?.clear()
            }
        }
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val now = System.currentTimeMillis()
        cookies.removeAll { it.expiresAt <= now }
        if (cookies.none { it.name == "nexaro_session" && it.matches(url) }) {
            persistentStore?.load(url)?.let { restored ->
                cookies.removeAll { it.name == restored.name }
                cookies.add(restored)
            }
        }
        return cookies.filter { it.matches(url) }
    }

    @Synchronized
    fun clear() {
        cookies.clear()
        persistentStore?.clear()
    }

    @Synchronized
    internal fun size(): Int {
        cookies.removeAll { it.expiresAt <= System.currentTimeMillis() }
        return cookies.size
    }
}
