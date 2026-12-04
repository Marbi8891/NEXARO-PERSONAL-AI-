package com.nexaro.mobile.core.network

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import okhttp3.Cookie
import okhttp3.HttpUrl
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Persiste solo la cookie de sesión NEXARO. El contenido se cifra con AES-GCM y una clave
 * no exportable del Android Keystore. SharedPreferences guarda únicamente el ciphertext.
 */
internal class EncryptedSessionCookieStore(context: Context) {
    private val preferences = context.applicationContext.getSharedPreferences(
        "nexaro_secure_session",
        Context.MODE_PRIVATE,
    )

    @Synchronized
    fun save(cookie: Cookie, host: String) {
        if (cookie.name != SESSION_COOKIE_NAME) return
        if (
            !cookie.secure ||
            !cookie.httpOnly ||
            cookie.path != "/" ||
            cookie.domain != host ||
            cookie.expiresAt <= System.currentTimeMillis()
        ) {
            clear()
            return
        }

        val json = JSONObject()
            .put("name", cookie.name)
            .put("value", cookie.value)
            .put("host", host)
            .put("path", cookie.path)
            .put("expires_at", cookie.expiresAt)
        try {
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
            val ciphertext = cipher.doFinal(json.toString().toByteArray(Charsets.UTF_8))
            val payload = cipher.iv + ciphertext
            preferences.edit()
                .putString(STORAGE_KEY, Base64.encodeToString(payload, Base64.NO_WRAP))
                .apply()
        } catch (_: Exception) {
            // Si el Keystore no está disponible, se conserva la sesión solo en memoria.
            preferences.edit().remove(STORAGE_KEY).apply()
        }
    }

    @Synchronized
    fun load(url: HttpUrl): Cookie? {
        val encoded = preferences.getString(STORAGE_KEY, null) ?: return null
        return try {
            val payload = Base64.decode(encoded, Base64.NO_WRAP)
            require(payload.size > GCM_IV_BYTES)
            val iv = payload.copyOfRange(0, GCM_IV_BYTES)
            val ciphertext = payload.copyOfRange(GCM_IV_BYTES, payload.size)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(GCM_TAG_BITS, iv))
            val json = JSONObject(String(cipher.doFinal(ciphertext), Charsets.UTF_8))
            val host = json.getString("host")
            val expiresAt = json.getLong("expires_at")
            require(host == url.host)
            require(expiresAt > System.currentTimeMillis())
            Cookie.Builder()
                .name(json.getString("name"))
                .value(json.getString("value"))
                .hostOnlyDomain(host)
                .path(json.getString("path"))
                .expiresAt(expiresAt)
                .secure()
                .httpOnly()
                .build()
        } catch (_: Exception) {
            clear()
            null
        }
    }

    @Synchronized
    fun clear() {
        preferences.edit().remove(STORAGE_KEY).apply()
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEY_STORE).apply { load(null) }
        val existing = keyStore.getKey(KEY_ALIAS, null)
        if (existing is SecretKey) return existing

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEY_STORE)
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build(),
        )
        return generator.generateKey()
    }

    private companion object {
        const val ANDROID_KEY_STORE = "AndroidKeyStore"
        const val KEY_ALIAS = "nexaro.session.cookie.aes.v1"
        const val STORAGE_KEY = "encrypted_session_cookie"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val GCM_IV_BYTES = 12
        const val GCM_TAG_BITS = 128
        const val SESSION_COOKIE_NAME = "nexaro_session"
    }
}
