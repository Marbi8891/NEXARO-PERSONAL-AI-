package com.nexaro.mobile.core.network

import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.channels.trySendBlocking
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

data class NexaroUser(
    val id: String,
    val email: String,
    val role: String,
)

class NexaroApi(
    private val sessionCookieJar: SessionCookieJar = SessionCookieJar(),
) {
    private var server: HttpUrl? = null

    private val regularClient = OkHttpClient.Builder()
        .cookieJar(sessionCookieJar)
        .followRedirects(false)
        .followSslRedirects(false)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(45, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    private val streamingClient = regularClient.newBuilder()
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()

    fun configure(serverUrl: String) {
        val normalized = normalizeServerUrl(serverUrl)
        if (server != null && server != normalized) sessionCookieJar.clear()
        server = normalized
    }

    fun clearLocalSession() {
        sessionCookieJar.clear()
    }

    suspend fun login(email: String, password: String): NexaroUser =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            val payload = JSONObject()
                .put("email", email.trim())
                .put("password", password)
            val result = executeJson("api/auth/login", "POST", payload)
            result.optJSONObject("user")?.toUser()
                ?: throw ApiException(502, "El servidor no devolvió los datos de usuario.")
        }

    suspend fun currentUser(): NexaroUser =
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            try {
                executeJson("api/auth/me", "GET").optJSONObject("user")?.toUser()
                    ?: throw ApiException(502, "Respuesta de sesión no válida.")
            } catch (error: ApiException) {
                if (error.statusCode == 401) sessionCookieJar.clear()
                throw error
            }
        }

    suspend fun logout() {
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
            try {
                executeJson("api/auth/logout", "POST", JSONObject())
            } finally {
                sessionCookieJar.clear()
            }
        }
    }

    fun chatStream(
        message: String,
        conversationId: String?,
        agent: String = "general",
        model: String? = null,
    ): Flow<JSONObject> = callbackFlow {
        val serverUrl = requireServer()
        val payload = JSONObject()
            .put("message", message.trim())
            .put("agent", agent)
        if (!conversationId.isNullOrBlank()) payload.put("conversation_id", conversationId)
        if (!model.isNullOrBlank()) payload.put("model", model)

        val request = Request.Builder()
            .url(serverUrl.newBuilder().addPathSegments("api/chat/stream").build())
            .header("Accept", "text/event-stream")
            .header("Origin", originOf(serverUrl))
            .post(payload.toString().toRequestBody(JSON_MEDIA_TYPE))
            .build()

        val call = streamingClient.newCall(request)
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, error: IOException) {
                close(ApiException(0, "Se ha interrumpido la conexión con NEXARO.", error))
            }

            override fun onResponse(call: Call, response: Response) {
                response.use { openResponse ->
                    if (!openResponse.isSuccessful) {
                        close(readApiError(openResponse))
                        return
                    }
                    val body = openResponse.body
                    if (body == null) {
                        close(ApiException(502, "El servidor devolvió una respuesta vacía."))
                        return
                    }

                    try {
                        val parser = SseDataParser()
                        body.charStream().buffered().use { reader ->
                            while (!call.isCanceled) {
                                val line = reader.readLine() ?: break
                                parser.acceptLine(line)?.let { event ->
                                    if (trySendBlocking(event).isFailure) {
                                        call.cancel()
                                        return
                                    }
                                }
                            }
                            parser.finish()?.let { event -> trySendBlocking(event) }
                        }
                        close()
                    } catch (error: Exception) {
                        if (!call.isCanceled) {
                            close(ApiException(0, "No se ha podido leer la respuesta de NEXARO.", error))
                        }
                    }
                }
            }
        })

        awaitClose { call.cancel() }
    }

    private fun executeJson(
        path: String,
        method: String,
        payload: JSONObject? = null,
    ): JSONObject {
        val url = requireServer().newBuilder().addPathSegments(path).build()
        val builder = Request.Builder()
            .url(url)
            .header("Accept", "application/json")
            .header("Origin", originOf(url))

        if (payload != null) {
            builder.method(method, payload.toString().toRequestBody(JSON_MEDIA_TYPE))
                .header("Content-Type", "application/json")
        } else {
            builder.get()
        }

        regularClient.newCall(builder.build()).execute().use { response ->
            if (!response.isSuccessful) throw readApiError(response)
            val content = response.body?.string().orEmpty()
            return try {
                JSONObject(content)
            } catch (error: Exception) {
                throw ApiException(502, "El servidor devolvió JSON no válido.", error)
            }
        }
    }

    private fun requireServer(): HttpUrl =
        server ?: throw IllegalStateException("Configura primero la dirección HTTPS de NEXARO.")

    private fun readApiError(response: Response): ApiException {
        val body = response.body?.string().orEmpty()
        val detail = try {
            val json = JSONObject(body)
            json.optString("detail").ifBlank { json.optString("message") }
        } catch (_: Exception) {
            ""
        }
        val fallback = when (response.code) {
            401 -> "La sesión ha caducado o las credenciales no son correctas."
            403 -> "NEXARO ha rechazado la petición por permisos u origen no autorizado."
            429 -> "Has alcanzado el límite de peticiones. Espera un momento."
            in 500..599 -> "NEXARO tiene un problema interno. Inténtalo más tarde."
            else -> "La petición ha fallado (HTTP ${response.code})."
        }
        return ApiException(response.code, detail.ifBlank { fallback })
    }

    private fun JSONObject.toUser(): NexaroUser = NexaroUser(
        id = optString("id"),
        email = optString("email"),
        role = optString("role"),
    )

    companion object {
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()

        internal fun normalizeServerUrl(raw: String): HttpUrl {
            val parsed = raw.trim().toHttpUrlOrNull()
                ?: throw IllegalArgumentException("Escribe una dirección HTTPS válida.")
            require(parsed.isHttps) { "Por seguridad, el servidor debe usar HTTPS." }
            require(parsed.username.isEmpty() && parsed.password.isEmpty()) {
                "No incluyas credenciales dentro de la dirección del servidor."
            }
            require(parsed.encodedPath == "/" && parsed.query == null && parsed.fragment == null) {
                "Introduce solo el dominio del servidor, sin rutas ni parámetros."
            }
            return parsed.newBuilder().encodedPath("/").build()
        }

        private fun originOf(url: HttpUrl): String {
            val defaultPort = if (url.isHttps) 443 else 80
            val portPart = if (url.port == defaultPort) "" else ":${url.port}"
            return "${url.scheme}://${url.host}$portPart"
        }
    }
}

class ApiException(
    val statusCode: Int,
    override val message: String,
    cause: Throwable? = null,
) : IOException(message, cause)
