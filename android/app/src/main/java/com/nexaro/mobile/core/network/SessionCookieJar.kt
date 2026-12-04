package com.nexaro.mobile.core.network

import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl

/**
 * Cookie jar únicamente en memoria. Las cookies HttpOnly de sesión nunca se copian
 * a preferencias, archivos ni logs. Se vacía al cerrar sesión o recibir un 401.
 */
class SessionCookieJar : CookieJar {
    private val cookies = mutableListOf<Cookie>()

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
            if (incoming.expiresAt > now) this.cookies.add(incoming)
        }
    }

    @Synchronized
    override fun loadForRequest(url: HttpUrl): List<Cookie> {
        val now = System.currentTimeMillis()
        cookies.removeAll { it.expiresAt <= now }
        return cookies.filter { it.matches(url) }
    }

    @Synchronized
    fun clear() {
        cookies.clear()
    }

    @Synchronized
    internal fun size(): Int {
        cookies.removeAll { it.expiresAt <= System.currentTimeMillis() }
        return cookies.size
    }
}
